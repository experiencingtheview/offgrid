"""Emergency water finder: offline source notes and treatment guidance.

OffGrid does not have a water map, a spring database or a location service.
It cannot find water physically and cannot promise a source is safe.  This
module keeps the water sources you already know about, warns about unsafe
collection and gives treatment steps from official guidance.

Rules kept here:

* Every warning has a plain why, how to recognize it, a safe procedure, a
  stop-and-get-help line and official sources.
* Boiling kills germs, but it does NOT make water with harmful chemicals or
  radioactive material drinkable.
* OffGrid does not give bleach or iodine doses.  Follow the product label and
  local official instructions.
* Local advisories and emergency services have the final word.
"""

from __future__ import annotations

import argparse
import json
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "water.json"
SCHEMA_VERSION = 1
MAX_SOURCES = 200
MAX_NAME = 120
MAX_LOCATION = 200
MAX_NOTES = 600

KINDS = ("rain", "spring", "well", "surface", "tap", "other")
RELIABILITY = ("good", "fair", "unknown", "bad")
TESTED = ("tested", "untested", "unknown")

SOURCE_IDS = (
    "cdc-water-safe",
    "cdc-water-advisory",
    "cdc-water-boil-limit",
    "cdc-water-storage",
    "cdc-water-treatment",
    "ready-water",
    "nws-flood",
)

STATE_NOTE = (
    "OffGrid has no water map or spring database and does not locate water "
    "physically. Use your own knowledge of the site, local officials and "
    "safe treatment steps."
)

_NO_DOSES_NOTE = (
    "OffGrid does not give bleach or iodine doses. Follow the product label "
    "and local official instructions."
)

_CONTAMINATION_RE = re.compile(
    r"\b(?:flood(?:water|ed|ing)?|chemical(?:s|ly)?|fuel|gasoline|diesel|"
    r"kerosene|solvent|pesticide|herbicide|sewage|sewer|mine|tailings|"
    r"runoff|sheen|oil|antifreeze|battery\s+acid)\b",
    re.IGNORECASE,
)
_DO_NOT_DRINK_RE = re.compile(r"\bdo[- ]not[- ]drink\b", re.IGNORECASE)
_BOIL_ADVISORY_RE = re.compile(r"\bboil[- ]water\s+advisory\b", re.IGNORECASE)


class WaterError(ValueError):
    """A plain-language water source or input problem the user can fix."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "sources": []}


def _load_state(root: Path) -> Dict[str, Any]:
    path = _state_path(root)
    raw = read_private_json(Path(root).expanduser(), path)
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    rows = raw.get("sources")
    if isinstance(rows, list):
        cleaned: List[Dict[str, Any]] = []
        for row in rows[:MAX_SOURCES]:
            if not isinstance(row, Mapping):
                continue
            name = _clean(row.get("name"), MAX_NAME)
            if not name:
                continue
            kind = str(row.get("kind") or "other").strip().lower()
            reliability = str(row.get("reliability") or "unknown").strip().lower()
            tested = str(row.get("tested") or "unknown").strip().lower()
            cleaned.append(
                {
                    "id": _clean(row.get("id"), 32) or uuid.uuid4().hex[:8],
                    "name": name,
                    "kind": kind if kind in KINDS else "other",
                    "location": _clean(row.get("location"), MAX_LOCATION),
                    "reliability": reliability if reliability in RELIABILITY else "unknown",
                    "tested": tested if tested in TESTED else "unknown",
                    "notes": _clean(row.get("notes"), MAX_NOTES),
                    "added_at": _clean(row.get("added_at"), 40),
                }
            )
        state["sources"] = cleaned
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    base = Path(root).expanduser()
    path = _state_path(base)
    if not safe_state_path(base, path):
        raise WaterError("the water source file path is not safe to write")
    write_private_json(
        base,
        path,
        {
            "version": SCHEMA_VERSION,
            "sources": list(state.get("sources") or [])[:MAX_SOURCES],
        },
        error_cls=WaterError,
        invalid_message="the water source file path is not safe to write",
        failure_prefix="the water source file could not be saved",
    )


def _log(root: Path, category: str, title: str, detail: str, **meta: Any) -> None:
    try:
        log_record(root, category, "water", title, detail, meta=meta)
    except FieldLogError:
        pass


def _level_rank(level: str) -> int:
    return {"none": 0, "notice": 1, "warning": 2, "critical": 3}.get(level, 0)


def _safety(
    ident: str,
    level: str,
    title: str,
    why: str,
    recognize: Sequence[str],
    safe_procedure: Sequence[str],
    stop_and_get_help: str,
    source_ids: Sequence[str],
) -> Dict[str, Any]:
    return {
        "id": ident,
        "level": level,
        "title": title,
        "why": why,
        "recognize": list(recognize),
        "safe_procedure": list(safe_procedure),
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
    }


def _source_line(row: Mapping[str, Any]) -> str:
    bits = [f"{row['name']} ({row['kind']})"]
    if row.get("location"):
        bits.append(f"at {row['location']}")
    bits.append(f"reliability {row['reliability']}")
    bits.append(f"test {row['tested']}")
    return " | ".join(bits)


def _safety_text(block: Mapping[str, Any], indent: str = "  ") -> List[str]:
    lines = [f"{indent}{block['level'].upper()}: {block['title']}"]
    lines.append(f"{indent}  Why: {block['why']}")
    lines.append(f"{indent}  Recognize: {' '.join(block['recognize'])}")
    lines.append(f"{indent}  Safe procedure: {' '.join(block['safe_procedure'])}")
    lines.append(f"{indent}  Get help: {block['stop_and_get_help']}")
    for source in block.get("sources") or []:
        lines.append(
            f"{indent}  Source: {source['publisher']}, {source['title']} ({source['url']})"
        )
    return lines


# ---------------------------------------------------------------------------
# shared guidance blocks
# ---------------------------------------------------------------------------
def _flood_warning() -> Dict[str, Any]:
    return _safety(
        "floodwater",
        "critical",
        "Never enter floodwater to collect water",
        (
            "Floodwater can move fast, hide washed-out ground and carry germs, "
            "fuel, sewage or chemicals. The National Weather Service says six "
            "inches of fast-moving water can knock over an adult, twelve inches "
            "can carry away most cars, and it is never safe to walk or drive "
            "into flood waters."
        ),
        [
            "Moving or standing water covering a road, path or low ground",
            "Brown or muddy water, floating debris or a nearby dry wash or arroyo filling",
            "Downed power lines, damaged tanks or a fuel or chemical sheen on the water",
        ],
        [
            "Do not walk, swim or drive into floodwater, even to reach a spring, well or tank.",
            "Wait for the water to go down and for local officials to say it is safe.",
            "Use stored water, commercially bottled water or an unaffected source you can reach safely.",
            "Keep children and pets away from the water.",
        ],
        (
            "If someone is swept away, trapped or in the water, call local emergency "
            "services right away. Do not enter the water to rescue them."
        ),
        ["nws-flood", "cdc-water-safe"],
    )


def _chemical_warning() -> Dict[str, Any]:
    return _safety(
        "chemical-contamination",
        "critical",
        "Boiling will not make chemically contaminated water safe",
        (
            "Boiling kills germs, but it does not remove harmful chemicals or "
            "radioactive material. If water may be contaminated by fuel, "
            "pesticides, mine runoff, sewage or other chemicals, boiling will "
            "not make it drinkable."
        ),
        [
            "Fuel, solvent, pesticide or sewage odor; a rainbow sheen or oily film; odd color",
            "A spill, dump, mine, industrial site, fuel tank or heavy runoff uphill or nearby",
            "A local 'do not drink' advisory, dead fish or plants, or a warning from neighbors",
        ],
        [
            "Do not collect, boil or drink it. Find another source.",
            "Use commercially bottled water or a source local officials confirm is safe.",
            "Follow local water advisories and emergency instructions.",
            "Keep it away from drinking containers and wash hands after any contact.",
        ],
        (
            "If someone drank it or has symptoms after contact, call local emergency "
            "services or Poison Help. Follow their instructions."
        ),
        ["cdc-water-boil-limit", "cdc-water-advisory"],
    )


def _do_not_drink_warning(name: str) -> Dict[str, Any]:
    block = _safety(
        "do-not-drink-advisory",
        "critical",
        f"Do-not-drink advisory for {name}",
        (
            "A 'do not drink' advisory means the water may contain chemicals or "
            "toxins that can make you sick if swallowed. Local officials say to "
            "use commercially bottled water for drinking and cooking."
        ),
        [
            "Local officials issued a do-not-drink advisory for this supply",
            "Your notes mark the source as under a do-not-drink or similar advisory",
        ],
        [
            "Use commercially bottled water for drinking, cooking, brushing teeth and making ice.",
            "Do not boil this water to try to fix chemical contamination; boiling does not remove chemicals.",
            "Follow the local advisory until officials say the water is safe again.",
            "Use a different water source that is confirmed safe.",
        ],
        (
            "If someone drank the water and feels ill, call local emergency services "
            "or Poison Help, and follow their instructions."
        ),
        ["cdc-water-advisory", "cdc-water-boil-limit"],
    )
    block["source_name"] = name
    return block


def _boil_advisory_warning(name: str) -> Dict[str, Any]:
    block = _safety(
        "boil-water-advisory",
        "warning",
        f"Boil-water advisory for {name}",
        (
            "A boil-water advisory means tap water may contain germs that could "
            "make you sick. Local officials say to use commercially bottled water "
            "or boil the water before using it."
        ),
        [
            "Local officials issued a boil-water advisory for this supply",
            "Your notes mention a boil-water advisory",
        ],
        [
            "Use commercially bottled water, or bring clear water to a full rolling boil for 1 minute.",
            "At elevations above 6,500 feet, boil for 3 minutes.",
            "If the water is cloudy, filter it through a clean cloth, paper towel or coffee filter first, or let it settle.",
            "Allow boiled water to cool before use and store it in clean containers with tight covers.",
        ],
        (
            "If someone has ongoing vomiting, diarrhea or severe weakness, call local "
            "health services or emergency services. Follow official instructions."
        ),
        ["cdc-water-advisory", "cdc-water-safe"],
    )
    block["source_name"] = name
    return block


def guidance() -> Dict[str, Any]:
    """Return offline source options and safety notes.  No map or locator."""
    options = [
        {
            "name": "Stored or commercially bottled water",
            "detail": (
                "Use sealed commercially bottled water or water you stored before "
                "the emergency. Ready.gov gives a planning estimate of about one "
                "gallon per person per day for several days for drinking and "
                "sanitation."
            ),
            "source_ids": ["ready-water", "cdc-water-advisory"],
        },
        {
            "name": "Protected well or spring you already know is safe",
            "detail": (
                "If you know the source and local officials have not issued an "
                "advisory, protect it from animals, runoff and containers that "
                "held chemicals. If you are not sure it is safe, treat it before "
                "drinking."
            ),
            "source_ids": ["cdc-water-safe", "cdc-water-storage"],
        },
        {
            "name": "Rain catchment or dew",
            "detail": (
                "Collect only in clean containers that never held toxic chemicals. "
                "Do not collect runoff from a roof or ground with fuel, chemicals, "
                "pesticides or bird or animal waste without treating it, and treat "
                "it before drinking."
            ),
            "source_ids": ["cdc-water-safe", "cdc-water-storage"],
        },
        {
            "name": "Surface water: stream, pond, lake or river",
            "detail": (
                "Treat all surface water before drinking. Filter cloudy water "
                "first, then boil it or filter and disinfect it following the "
                "product label. Do not collect from floodwater."
            ),
            "source_ids": ["cdc-water-safe", "nws-flood"],
        },
    ]
    avoid = [
        "Floodwater, or any water you must walk or drive through to reach.",
        "Water with fuel, chemical, sewage or pesticide odor, a rainbow sheen, odd color or dead fish.",
        "Containers that held bleach, pesticides, petroleum products or other toxic chemicals.",
        "Water covered by a local do-not-drink advisory.",
    ]
    warnings = [_flood_warning(), _chemical_warning()]
    return {
        "summary": STATE_NOTE,
        "options": options,
        "avoid": avoid,
        "warnings": warnings,
        "note": _NO_DOSES_NOTE,
        "sources": source_records(SOURCE_IDS),
    }


def treatment() -> Dict[str, Any]:
    """Return safe treatment steps with their limits and sources."""
    boiling = {
        "id": "boiling",
        "name": "Boiling (best way to kill germs)",
        "steps": [
            "Choose the clearest available water. If it is cloudy, first filter it through a clean cloth, paper towel or coffee filter, or let it settle and draw off the clear water.",
            "Bring the clear water to a full rolling boil for 1 minute.",
            "At elevations above 6,500 feet, boil for 3 minutes.",
            "Allow the water to cool before use.",
            "Store cooled water in clean containers with tight covers.",
        ],
        "limits": (
            "Boiling kills germs but will NOT make water with harmful chemicals or "
            "radioactive material drinkable. If contamination is possible, use "
            "commercially bottled water or another source confirmed safe."
        ),
        "sources": source_records(
            ["cdc-water-safe", "cdc-water-advisory", "cdc-water-boil-limit"]
        ),
    }
    filter_then_disinfect = {
        "id": "filter_then_disinfect",
        "name": "Filter, then disinfect",
        "steps": [
            "If the water is cloudy, filter it through a clean cloth, paper towel or coffee filter, or let it settle first.",
            "Follow the product label for the filter and the disinfectant.",
            "Use a filter first, then disinfect the filtered water, as CDC describes for hiking, camping and travel water.",
            "Store treated water in clean containers with tight covers.",
        ],
        "limits": (
            "Chemical disinfectants do not work as well as boiling for some "
            "parasites, including Cryptosporidium and Giardia. Follow the product "
            "label. OffGrid does not give bleach or iodine doses. Do not use "
            "chemical disinfectants on water that may contain harmful chemicals."
        ),
        "sources": source_records(["cdc-water-safe", "cdc-water-treatment"]),
    }
    storage = {
        "id": "storage",
        "name": "Safe storage",
        "steps": [
            "Use clean, safe storage containers with tight covers that keep contaminants out.",
            "Do not use containers that previously held toxic chemicals such as bleach, pesticides or petroleum products.",
            "Keep stored water away from fuel, pesticides and other chemicals.",
            "Label stored water with the date and source.",
        ],
        "limits": (
            "Safe containers reduce contamination, but they do not make unsafe "
            "water safe. Treat water first when needed and follow local advisories."
        ),
        "sources": source_records(["cdc-water-storage", "cdc-water-boil-limit"]),
    }
    return {
        "methods": [boiling, filter_then_disinfect, storage],
        "planning": (
            "Ready.gov planning estimate: about one gallon of water per person per "
            "day for several days, for drinking and sanitation."
        ),
        "note": _NO_DOSES_NOTE,
        "sources": source_records(SOURCE_IDS),
    }


# ---------------------------------------------------------------------------
# main class
# ---------------------------------------------------------------------------
class WaterFinder:
    """Local water source notes with sourced safety and treatment guidance."""

    def __init__(self, root: Any = ".", *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self._state = _load_state(self.root)

    def add_source(
        self,
        name: Any,
        *,
        kind: str = "surface",
        location: str = "",
        reliability: str = "unknown",
        tested: str = "unknown",
        notes: str = "",
    ) -> Dict[str, Any]:
        clean_name = _clean(name, MAX_NAME)
        if not clean_name:
            raise WaterError("give the water source a name")
        kind_text = str(kind or "").strip().lower()
        if kind_text not in KINDS:
            raise WaterError("kind must be one of: " + ", ".join(KINDS))
        reliability_text = str(reliability or "").strip().lower()
        if reliability_text not in RELIABILITY:
            raise WaterError(
                "reliability must be one of: " + ", ".join(RELIABILITY)
            )
        tested_text = str(tested or "").strip().lower()
        if tested_text not in TESTED:
            raise WaterError("tested must be one of: " + ", ".join(TESTED))
        if len(self._state["sources"]) >= MAX_SOURCES:
            raise WaterError(
                f"the source list is full (maximum {MAX_SOURCES}); keep a shorter local list"
            )
        taken = {row["id"] for row in self._state["sources"]}
        ident = uuid.uuid4().hex[:8]
        while ident in taken:
            ident = uuid.uuid4().hex[:8]
        row = {
            "id": ident,
            "name": clean_name,
            "kind": kind_text,
            "location": _clean(location, MAX_LOCATION),
            "reliability": reliability_text,
            "tested": tested_text,
            "notes": _clean(notes, MAX_NOTES),
            "added_at": utc_stamp(self.clock),
        }
        self._state["sources"].append(row)
        _save_state(self.root, self._state)
        _log(
            self.root,
            "decision",
            "Water source saved",
            f"{row['name']} ({row['kind']}) with test status {row['tested']}.",
        )
        return dict(row)

    def list_sources(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._state["sources"]]

    def find_source(self, name_or_id: Any) -> Dict[str, Any]:
        key = _clean(name_or_id, MAX_NAME).casefold()
        if not key:
            raise WaterError("give a water source name or id")
        rows = self._state["sources"]
        for row in rows:
            if row["id"] == key:
                return dict(row)
        exact = [row for row in rows if row["name"].casefold() == key]
        if len(exact) == 1:
            return dict(exact[0])
        if len(exact) > 1:
            raise WaterError(
                "more than one source has that name; use the id shown in the list"
            )
        partial = [row for row in rows if key in row["name"].casefold()]
        if len(partial) == 1:
            return dict(partial[0])
        if len(partial) > 1:
            raise WaterError(
                "more than one source matches that name; use the id shown in the list"
            )
        raise WaterError(f"no water source named {name_or_id!r} is saved")

    def warnings_for(self, source: Mapping[str, Any]) -> List[Dict[str, Any]]:
        """Return safety warnings for one saved source."""
        name = str(source.get("name") or "this source")
        kind = str(source.get("kind") or "other")
        tested = str(source.get("tested") or "unknown")
        reliability = str(source.get("reliability") or "unknown")
        text = " ".join(
            [str(source.get("location") or ""), str(source.get("notes") or "")]
        )
        warnings: List[Dict[str, Any]] = []

        contaminated = bool(_CONTAMINATION_RE.search(text))
        do_not_drink = bool(_DO_NOT_DRINK_RE.search(text))
        boil_adv = bool(_BOIL_ADVISORY_RE.search(text))

        if do_not_drink:
            warnings.append(_do_not_drink_warning(name))
        elif contaminated:
            block = _safety(
                f"contamination-{source.get('id', 'source')}",
                "critical",
                f"Possible chemical or flood contamination at {name}",
                (
                    "Boiling will not make water with harmful chemicals or "
                    "radioactive material drinkable. Floodwater and runoff can "
                    "also carry germs, fuel, sewage and hidden hazards."
                ),
                [
                    "Fuel, chemical or sewage odor, a rainbow sheen, odd color or dead fish or plants",
                    "Nearby spill, fuel tank, dump, mine, industrial runoff or floodwater",
                    "Your note mentions floodwater, chemicals, fuel, sewage or runoff",
                ],
                [
                    "Do not collect, boil or drink this water. Find another source.",
                    "Use commercially bottled water or a source local officials confirm is safe.",
                    "Do not walk or drive into floodwater to reach any source.",
                    "Follow local water advisories and emergency instructions.",
                ],
                (
                    "If someone drank this water or has symptoms, call local emergency "
                    "services or Poison Help and follow their instructions."
                ),
                ["cdc-water-boil-limit", "cdc-water-advisory", "nws-flood"],
            )
            block["source_id"] = source.get("id", "")
            block["source_name"] = name
            warnings.append(block)

        if boil_adv:
            warnings.append(_boil_advisory_warning(name))

        if reliability == "bad":
            block = _safety(
                f"bad-source-{source.get('id', 'source')}",
                "warning",
                f"{name} is marked as a bad source",
                (
                    "You marked this source as bad, which can mean it is unsafe, "
                    "unreliable or likely contaminated. Using it could make people "
                    "sick or leave you without water when you need it."
                ),
                ["Reliability is marked 'bad' in your notes"],
                [
                    "Prefer stored or commercially bottled water or another source that is confirmed safe.",
                    "If you must use it, treat it first and follow local official instructions.",
                    "Update the note when the source is tested or conditions change.",
                ],
                (
                    "If the only water available is marked bad and you have no safe "
                    "option, contact local emergency services or officials for help."
                ),
                ["cdc-water-advisory", "cdc-water-safe"],
            )
            block["source_id"] = source.get("id", "")
            block["source_name"] = name
            warnings.append(block)

        if tested != "tested":
            if kind == "tap":
                if not (do_not_drink or boil_adv):
                    block = _safety(
                        f"tap-advisory-{source.get('id', 'source')}",
                        "notice",
                        f"Check local advisories for {name}",
                        (
                            "Tap water is usually treated, but an emergency can "
                            "bring a boil-water or do-not-drink advisory. The status "
                            "of this source is not recorded as tested in your notes."
                        ),
                        [
                            "Local news, official alerts or a notice from your water provider",
                            "Cloudy, odorous or discolored tap water",
                        ],
                        [
                            "Follow the local advisory: boil water 1 minute (3 minutes above 6,500 feet) or use commercially bottled water.",
                            "For a do-not-drink advisory, use commercially bottled water only.",
                            "Record the test or advisory status in your notes when you learn it.",
                        ],
                        (
                            "If you are not sure whether tap water is safe, use "
                            "commercially bottled water and check with local officials."
                        ),
                        ["cdc-water-advisory", "cdc-water-boil-limit"],
                    )
                    block["source_id"] = source.get("id", "")
                    block["source_name"] = name
                    warnings.append(block)
            else:
                block = _safety(
                    f"untested-{source.get('id', 'source')}",
                    "warning",
                    f"Treat {name} before drinking",
                    (
                        "Water from a surface, spring, well, rain or other source "
                        "can contain germs that cause illness. Boiling is the best "
                        "way to kill germs; chemical disinfectants do not work as "
                        "well as boiling for some parasites."
                    ),
                    [
                        "Not tested, or test status unknown, in your notes",
                        "Any stream, pond, lake, spring, well or rain catchment not confirmed safe by local officials",
                    ],
                    [
                        "If the water is cloudy, first filter it through a clean cloth, paper towel or coffee filter, or let it settle.",
                        "Bring clear water to a full rolling boil for 1 minute; at elevations above 6,500 feet boil for 3 minutes.",
                        "Or filter the water and then disinfect it, following the product label.",
                        "If the water may contain chemicals, fuel or floodwater, do not drink it even after boiling; find another source.",
                    ],
                    (
                        "If someone drinks untreated water and gets severe vomiting, "
                        "diarrhea or weakness, call local health services or emergency "
                        "services and follow their instructions."
                    ),
                    ["cdc-water-safe", "cdc-water-boil-limit", "cdc-water-advisory"],
                )
                block["source_id"] = source.get("id", "")
                block["source_name"] = name
                warnings.append(block)
        return warnings

    def plan(self) -> Dict[str, Any]:
        rows = self.list_sources()
        alerts: List[Dict[str, Any]] = []
        for row in rows:
            alerts.extend(self.warnings_for(row))
        level = "none"
        for block in alerts:
            if _level_rank(block["level"]) > _level_rank(level):
                level = block["level"]
        if level in ("warning", "critical"):
            _log(
                self.root,
                "alert" if level == "critical" else "decision",
                "Water plan has safety warnings",
                f"{len(alerts)} warning(s) for {len(rows)} saved source(s); top level {level}.",
            )
        note = (
            "No water sources saved yet. "
            + STATE_NOTE
            if not rows
            else STATE_NOTE
        )
        return {
            "level": level,
            "sources": rows,
            "alerts": alerts,
            "guidance": guidance(),
            "treatment": treatment(),
            "note": note,
            "sources_records": self.sources(),
        }

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)


# ---------------------------------------------------------------------------
# plain formatting
# ---------------------------------------------------------------------------
def format_source(row: Mapping[str, Any]) -> str:
    lines = [f"{row['name']} [{row['id']}]"]
    lines.append(
        f"  Kind: {row['kind']} | Reliability: {row['reliability']} | Test: {row['tested']}"
    )
    if row.get("location"):
        lines.append(f"  Location: {row['location']}")
    if row.get("notes"):
        lines.append(f"  Notes: {row['notes']}")
    return "\n".join(lines)


def format_plan(result: Mapping[str, Any]) -> str:
    lines = [f"Water plan: {result.get('level', 'none').upper()}"]
    lines.append(str(result.get("note") or ""))
    rows = result.get("sources") or []
    if not rows:
        lines.append("")
        lines.append("No saved sources. Add one with: offgrid water add-source \"Creek\" --kind surface --tested untested")
    else:
        lines.append("")
        lines.append(f"Saved sources ({len(rows)}):")
        for row in rows:
            lines.append("  - " + _source_line(row))
    alerts = result.get("alerts") or []
    if alerts:
        lines.append("")
        lines.append("Safety warnings:")
        for block in alerts:
            lines.extend(_safety_text(block))
    guide = result.get("guidance") or {}
    if guide:
        lines.append("")
        lines.append("Offline options:")
        lines.append("  " + str(guide.get("summary") or ""))
        for option in guide.get("options") or []:
            lines.append(f"  - {option['name']}: {option['detail']}")
        lines.append("  Avoid:")
        for item in guide.get("avoid") or []:
            lines.append(f"    - {item}")
    lines.append("")
    lines.append(_NO_DOSES_NOTE)
    return "\n".join(lines)


def format_treatment(data: Mapping[str, Any]) -> str:
    lines = ["Water treatment guidance"]
    for method in data.get("methods") or []:
        lines.append("")
        lines.append(f"{method['name']}")
        for index, step in enumerate(method.get("steps") or [], 1):
            lines.append(f"  {index}. {step}")
        lines.append(f"  Limit: {method['limits']}")
        for source in method.get("sources") or []:
            lines.append(f"  Source: {source['publisher']}, {source['title']} ({source['url']})")
    lines.append("")
    lines.append(str(data.get("planning") or ""))
    lines.append(str(data.get("note") or _NO_DOSES_NOTE))
    return "\n".join(lines)


def format_guidance(data: Mapping[str, Any]) -> str:
    lines = [str(data.get("summary") or STATE_NOTE), ""]
    for option in data.get("options") or []:
        lines.append(f"- {option['name']}: {option['detail']}")
    lines.append("")
    lines.append("Avoid:")
    for item in data.get("avoid") or []:
        lines.append(f"- {item}")
    for block in data.get("warnings") or []:
        lines.append("")
        lines.extend(_safety_text(block))
    lines.append("")
    lines.append(_NO_DOSES_NOTE)
    return "\n".join(lines)


def format_citations(rows: Sequence[Mapping[str, Any]]) -> str:
    lines = []
    for row in rows:
        lines.append(f"- {row['publisher']}, {row['title']}")
        lines.append(f"  {row['url']}")
        lines.append(f"  Supports: {row['supports']}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=[
            "add-source",
            "list",
            "plan",
            "treatment",
            "guidance",
            "citations",
        ],
        help="add-source, list, plan, treatment, guidance or citations",
    )
    parser.add_argument("value", nargs="?", default="", help="source name for add-source")
    parser.add_argument("--name", default="", help="source name")
    parser.add_argument("--kind", default="surface", help="rain, spring, well, surface, tap or other")
    parser.add_argument("--location", default="", help="short place description")
    parser.add_argument("--reliability", default="unknown", help="good, fair, unknown or bad")
    parser.add_argument("--tested", default="unknown", help="tested, untested or unknown")
    parser.add_argument("--note", default="", help="short note about the source")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--workspace", default=".", help="workspace folder (default: current folder)"
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    ws = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "list") or "list"
    as_json = bool(getattr(args, "json", False))
    try:
        ws.mkdir(parents=True, exist_ok=True)
        finder = WaterFinder(ws)
        if action == "add-source":
            name = getattr(args, "name", "") or getattr(args, "value", "")
            row = finder.add_source(
                name,
                kind=getattr(args, "kind", "surface"),
                location=getattr(args, "location", ""),
                reliability=getattr(args, "reliability", "unknown"),
                tested=getattr(args, "tested", "unknown"),
                notes=getattr(args, "note", ""),
            )
            if as_json:
                _print_json(row)
            else:
                print(f"Saved water source {row['name']} [{row['id']}].")
                print("Run: offgrid water plan")
            return 0
        if action == "list":
            rows = finder.list_sources()
            if as_json:
                _print_json({"sources": rows, "count": len(rows)})
            elif not rows:
                print(
                    "No water sources are saved yet. Add one with: "
                    "offgrid water add-source \"Creek\" --kind surface --tested untested"
                )
            else:
                for index, row in enumerate(rows):
                    if index:
                        print("")
                    print(format_source(row))
            return 0
        if action == "plan":
            result = finder.plan()
            if as_json:
                _print_json(result)
            else:
                print(format_plan(result))
            return 1 if result["level"] in ("warning", "critical") else 0
        if action == "treatment":
            data = treatment()
            if as_json:
                _print_json(data)
            else:
                print(format_treatment(data))
            return 0
        if action == "guidance":
            data = guidance()
            if as_json:
                _print_json(data)
            else:
                print(format_guidance(data))
            return 0
        if action == "citations":
            rows = finder.sources()
            if as_json:
                _print_json(rows)
            else:
                print(format_citations(rows))
            return 0
        raise WaterError(f"unknown action: {action}")
    except (WaterError, OSError) as exc:
        print(f"Water finder could not finish: {exc}")
        return 2


if __name__ == "__main__":  # pragma: no cover
    _parser = argparse.ArgumentParser(prog="offgrid water")
    add_arguments(_parser)
    raise SystemExit(handle_cli(_parser.parse_args()))
