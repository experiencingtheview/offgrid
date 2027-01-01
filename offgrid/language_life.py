"""Life First sequencing for the OffGrid language lab.

Every language pack opens with the words a learner needs for their actual
life: medical and emergency help, water, travel and safety, food, people and
local rules.  The order uses the owner's saved learning/system profile when
one exists (generic keywords only; private profile text is never copied into
the result) and otherwise uses a sensible off-grid/travel default.

This module is pure data processing: stdlib only, no network, no model and no
storage.  The Language lab calls :func:`build_life_first` for each pack.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple

TITLE = "Life First"

LIFE_PRIORITY_INFO: Tuple[Dict[str, str], ...] = (
    {
        "id": "medical_emergency",
        "label": "Medical and emergency help",
        "default_reason": "Emergency and medical words come first in every pack.",
    },
    {
        "id": "power_water",
        "label": "Power and water",
        "default_reason": "Safe drinking water comes before general phrases.",
    },
    {
        "id": "travel_safety",
        "label": "Travel and safety",
        "default_reason": "Shelter, directions and danger warnings for travel.",
    },
    {
        "id": "food",
        "label": "Food",
        "default_reason": "Ask for food and explain food you cannot eat.",
    },
    {
        "id": "people",
        "label": "People and local help",
        "default_reason": "Ask people to speak English or repeat what they said.",
    },
    {
        "id": "region",
        "label": "Region and local rules",
        "default_reason": "Keep your local emergency number and local rules in mind.",
    },
)

_WATER_IDS = frozenset({"water", "unsafe-water"})
_FOOD_IDS = frozenset({"food", "cannot-eat"})
_PEOPLE_IDS = frozenset({"speak-english", "do-not-understand"})

_KEYWORD_GROUPS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    (
        "water",
        ("water", "rain", "well", "pump", "river", "stream", "spring"),
    ),
    (
        "power",
        ("solar", "battery", "batteries", "power", "electric", "electricity", "rig"),
    ),
    (
        "repair",
        ("repair", "wrench", "mechanic", "generator", "bike", "bicycle", "vehicle", "van", "rv"),
    ),
    (
        "life",
        (
            "travel",
            "trip",
            "road",
            "hike",
            "camp",
            "farm",
            "cabin",
            "apartment",
            "homestead",
            "village",
            "town",
            "school",
            "family",
            "children",
            "medical",
            "emergency",
            "off-grid",
            "offgrid",
        ),
    ),
)

_POSE_BY_GROUP = {
    # Order matters: water first, then power, then repair, then the master pose.
    "water": "scout-water.webp",
    "power": "scout-solar.webp",
    "repair": "scout-wrench.webp",
}

DEFAULT_POSE = "scout-master-fixed-eyes.webp"


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        return " ".join(_safe_text(item) for item in value if item is not None).strip()
    if isinstance(value, Mapping):
        parts: List[str] = []
        for key in ("title", "summary", "why", "keywords", "domain", "name"):
            if key in value:
                parts.append(_safe_text(value.get(key)))
        return " ".join(part for part in parts if part).strip()
    return str(value).strip()


def _profile_texts(profile: Mapping[str, Any] | None) -> List[str]:
    if not isinstance(profile, Mapping):
        return []
    texts: List[str] = []
    for key in (
        "local_context",
        "region",
        "goals",
        "topics",
        "custom_topics",
        "project",
        "project_template",
    ):
        text = _safe_text(profile.get(key))
        if text:
            texts.append(text)
    return texts


def _has_word(lower_text: str, word: str) -> bool:
    pattern = r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(word.casefold())
    return re.search(pattern, lower_text) is not None


def _matched_keywords(lower_text: str) -> List[str]:
    found: List[str] = []
    for _group, words in _KEYWORD_GROUPS:
        for word in words:
            if _has_word(lower_text, word) and word not in found:
                found.append(word)
    return found


def _groups_matched(lower_text: str) -> Dict[str, Tuple[str, ...]]:
    matched: Dict[str, List[str]] = {}
    for group, words in _KEYWORD_GROUPS:
        hits = [word for word in words if _has_word(lower_text, word)]
        if hits:
            matched[group] = hits
    return {key: tuple(value) for key, value in matched.items()}


def _row_text(row: Mapping[str, Any], key: str, fallback: str = "") -> str:
    value = row.get(key)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return fallback


def _row_id(row: Mapping[str, Any]) -> str:
    return str(row.get("id") or row.get("phrase_id") or "").strip()


def _base_text(row: Mapping[str, Any]) -> str:
    return _row_text(row, "base_text", _row_text(row, "en"))


def build_life_first(
    profile: Mapping[str, Any] | None,
    rows: Sequence[Mapping[str, Any]],
    code: str,
    base: str = "en",
) -> Dict[str, Any]:
    """Return the Life First sequence for one target language.

    ``rows`` are language phrase rows.  Every available row id appears once in
    ``phrase_ids``, ordered by life priority.  Only generic matched keywords
    are returned; raw profile text is never copied into the payload.
    """
    clean_rows: List[Mapping[str, Any]] = [
        row for row in (rows or ()) if isinstance(row, Mapping) and _row_id(row)
    ]
    texts = _profile_texts(profile)
    source = "owner-profile" if texts else "off-grid-default"
    lower = " ".join(texts).casefold()
    matched = _matched_keywords(lower)
    groups = _groups_matched(lower)

    profile_region = bool(_safe_text((profile or {}).get("region"))) if isinstance(profile, Mapping) else False
    profile_emergency = bool(
        _safe_text((profile or {}).get("emergency_number"))
    ) if isinstance(profile, Mapping) else False
    if profile_region or profile_emergency:
        source_note = (
            "Ordered from your saved local profile. Only generic matched keywords are shown here."
        )
    elif texts:
        source_note = (
            "Ordered from your saved local profile keywords. Your private profile text is not copied."
        )
    else:
        source_note = (
            "No local profile is saved, so this uses the off-grid and travel default order."
        )

    buckets: Dict[str, List[str]] = {
        item["id"]: [] for item in LIFE_PRIORITY_INFO
    }
    seen: set[str] = set()

    def add(priority_id: str, row_id: str) -> None:
        if row_id and row_id not in seen:
            seen.add(row_id)
            buckets[priority_id].append(row_id)

    for row in clean_rows:
        ident = _row_id(row)
        category = str(row.get("category") or "").strip().lower()
        if category in ("emergency", "medical"):
            add("medical_emergency", ident)
        elif ident in _WATER_IDS:
            add("power_water", ident)
        elif category in ("shelter", "navigation") or (
            category == "safety" and ident not in _PEOPLE_IDS
        ):
            add("travel_safety", ident)
        elif ident in _FOOD_IDS or category == "water_food":
            add("food", ident)
        elif ident in _PEOPLE_IDS or category == "safety":
            add("people", ident)
        else:
            # Unknown future rows still appear, in the travel/safety block
            # after the known life-critical phrases.
            add("travel_safety", ident)

    # Any row that somehow did not match still gets a place, once.
    for row in clean_rows:
        ident = _row_id(row)
        if ident not in seen:
            add("travel_safety", ident)

    power_hit = bool(groups.get("power"))
    water_hit = bool(groups.get("water"))
    reasons: Dict[str, str] = {
        "medical_emergency": LIFE_PRIORITY_INFO[0]["default_reason"],
        "power_water": (
            "Your profile mentions water or power, so drinking-water words open this block."
            if (power_hit or water_hit)
            else LIFE_PRIORITY_INFO[1]["default_reason"]
        ),
        "travel_safety": (
            "Travel and safety come before general curriculum."
        ),
        "food": LIFE_PRIORITY_INFO[3]["default_reason"],
        "people": (
            "Ask people for help in their language."
        ),
        "region": (
            "Your saved region and emergency number stay as a local reminder."
            if (profile_region or profile_emergency)
            else "Add your region in setup to make local rules a stronger reminder."
        ),
    }
    keyword_text = ", ".join(matched[:8])
    if keyword_text:
        reasons["medical_emergency"] += " Matched profile keywords: %s." % keyword_text

    gap_notes: Dict[str, str] = {
        "medical_emergency": "",
        "power_water": (
            "Tier 1 has drinking-water phrases only. No verified power-system words "
            "(solar, battery, generator) exist yet; Tier 2 content is needed."
            if power_hit
            else "Tier 1 has drinking-water phrases only; power-system words need Tier 2."
        ),
        "travel_safety": "",
        "food": "",
        "people": (
            "Tier 1 has only help-from-people phrases. Greetings, introductions, "
            "thanks and small talk need Tier 2 phrases."
        ),
        "region": (
            "Region and emergency number are reminders only; Tier 1 has no verified "
            "local-rule phrases."
        ),
    }

    priorities: List[Dict[str, Any]] = []
    gaps: List[str] = []
    all_ids: List[str] = []
    for item in LIFE_PRIORITY_INFO:
        priority_id = item["id"]
        ids = buckets[priority_id]
        status = "covered" if ids else "gap"
        gap_note = gap_notes.get(priority_id, "")
        # The people and region blocks always explain what Tier 1 cannot cover.
        if priority_id in ("people", "region") and gap_note and gap_note not in gaps:
            gaps.append(gap_note)
        if priority_id == "power_water" and power_hit and gap_note and gap_note not in gaps:
            gaps.append(gap_note)
        if status == "gap" and gap_note and gap_note not in gaps:
            gaps.append(gap_note)
        if status == "gap" and not gap_note:
            gap_note = item["default_reason"]
        priorities.append(
            {
                "id": priority_id,
                "label": item["label"],
                "reason": reasons[priority_id],
                "phrase_ids": list(ids),
                "status": status,
                "gap_note": gap_note,
            }
        )
        all_ids.extend(ids)

    # Safety net: every row id exactly once, preserving priority order.
    for row in clean_rows:
        ident = _row_id(row)
        if ident not in all_ids:
            all_ids.append(ident)

    pose = DEFAULT_POSE
    for group in ("water", "power", "repair"):
        if groups.get(group):
            pose = _POSE_BY_GROUP.get(group, DEFAULT_POSE)
            break

    subtitle = (
        "Words for your life first: emergency help, water, travel and safety "
        "before general phrases."
    )
    return {
        "title": TITLE,
        "subtitle": subtitle,
        "source": source,
        "source_note": source_note,
        "priorities": priorities,
        "phrase_ids": all_ids,
        "phrases": len(all_ids),
        "gaps": gaps,
        "scout_pose": pose,
        "profile_keywords": matched[:12],
        "language": str(code or "").strip().lower(),
        "base_language": str(base or "en").strip().lower() or "en",
    }


__all__ = [
    "DEFAULT_POSE",
    "LIFE_PRIORITY_INFO",
    "TITLE",
    "build_life_first",
]
