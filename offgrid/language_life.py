"""Life First sequencing for the OffGrid language lab.

Every language pack opens with the words a learner needs for their actual
life: medical and emergency help, water, power, travel and safety, food,
people and local rules.  The order uses the owner's saved learning/system
profile when one exists (generic keywords only; private profile text is never
copied into the result) and otherwise uses a sensible off-grid/travel default.

Profile keywords reorder the life blocks and bring matching phrases first.
Where Tier 1 has no verified phrase for a matched topic (for example solar
power, a rig repair or a local rule), the gap is reported instead of inventing
words.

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

_POSE_GROUPS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    (
        "water",
        ("water", "rain", "well", "pump", "river", "stream", "spring", "tank", "drinking"),
    ),
    (
        "power",
        ("solar", "battery", "batteries", "power", "electric", "electricity", "rig", "inverter", "generator", "grid", "propane"),
    ),
    (
        "repair",
        ("repair", "wrench", "mechanic", "generator", "bike", "bicycle", "vehicle", "van", "rv", "engine", "appliance"),
    ),
)

_BLOCK_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "medical_emergency": (
        "medical",
        "emergency",
        "doctor",
        "hospital",
        "medicine",
        "medication",
        "prescription",
        "hurt",
        "injury",
        "ambulance",
        "health",
        "clinic",
        "pain",
        "allergic",
        "accident",
        "first aid",
        "first-aid",
    ),
    "power_water": (
        "water",
        "rain",
        "well",
        "pump",
        "river",
        "stream",
        "spring",
        "tank",
        "drinking",
        "thirsty",
        "solar",
        "battery",
        "batteries",
        "power",
        "electric",
        "electricity",
        "rig",
        "inverter",
        "generator",
        "grid",
        "propane",
        "plumbing",
    ),
    "travel_safety": (
        "travel",
        "trip",
        "road",
        "hike",
        "camp",
        "van",
        "rv",
        "vehicle",
        "bike",
        "bicycle",
        "boat",
        "nomad",
        "route",
        "lost",
        "shelter",
        "sleep",
        "cold",
        "safety",
        "danger",
        "map",
        "directions",
        "off-grid",
        "offgrid",
    ),
    "food": (
        "food",
        "eat",
        "cook",
        "meal",
        "kitchen",
        "garden",
        "farm",
        "market",
        "grocery",
        "hungry",
        "allergy",
        "allergic",
        "vegetarian",
        "diet",
        "cannot eat",
    ),
    "people": (
        "family",
        "children",
        "kids",
        "child",
        "people",
        "neighbor",
        "neighbors",
        "neighbour",
        "neighbours",
        "community",
        "friends",
        "school",
        "partner",
        "wife",
        "husband",
        "team",
        "club",
    ),
    "region": (
        "region",
        "country",
        "state",
        "province",
        "city",
        "town",
        "village",
        "area",
        "local",
        "border",
        "resident",
        "rules",
        "laws",
        "language",
    ),
}

_PHRASE_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "water": ("water", "tank", "well", "pump", "rain", "river", "stream", "spring", "drinking", "thirsty"),
    "unsafe-water": ("unsafe", "contaminated", "boil", "dirty", "purify"),
    "food": ("food", "eat", "cook", "meal", "hungry", "grocery", "market", "kitchen", "farm", "garden"),
    "cannot-eat": ("allergy", "allergic", "vegetarian", "diet", "cannot eat"),
    "shelter": ("shelter", "cabin", "roof", "tent", "camp", "homeless"),
    "sleep": ("sleep", "night", "hotel", "lodging", "bed"),
    "cold": ("cold", "snow", "winter", "freeze"),
    "safe-place": ("safe", "safety", "danger"),
    "lost": ("lost", "travel", "trip", "road", "route", "hike", "nomad"),
    "nearest-town": ("town", "city", "village", "nearest"),
    "show-map": ("map", "directions", "navigate"),
    "road-north": ("north", "road", "highway"),
    "medicine": ("medicine", "medication", "prescription", "pharmacy"),
    "doctor": ("doctor", "clinic", "health", "nurse"),
    "hospital": ("hospital", "emergency room"),
    "hurt": ("hurt", "injury", "pain", "wound", "sick"),
    "help": ("emergency", "help", "danger", "accident"),
    "call-police": ("police", "theft", "crime", "authorities"),
    "call-ambulance": ("ambulance", "emergency", "medical"),
    "call-fire": ("fire", "smoke", "burn"),
    "i-need-help": ("help", "assistance", "support"),
    "speak-english": ("english", "language", "translate", "interpret", "spanish"),
    "do-not-understand": ("understand", "language", "translate", "interpret"),
}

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


def _hits(lower_text: str, words: Sequence[str]) -> Tuple[str, ...]:
    return tuple(word for word in words if _has_word(lower_text, word))


def _pose_groups(lower_text: str) -> Dict[str, Tuple[str, ...]]:
    matched: Dict[str, Tuple[str, ...]] = {}
    for group, words in _POSE_GROUPS:
        hits = _hits(lower_text, words)
        if hits:
            matched[group] = hits
    return matched


def _block_matches(lower_text: str) -> Dict[str, Tuple[str, ...]]:
    return {
        priority_id: hits
        for priority_id, hits in (
            (item["id"], _hits(lower_text, _BLOCK_KEYWORDS.get(item["id"], ())))
            for item in LIFE_PRIORITY_INFO
        )
        if hits
    }


def _phrase_matches(lower_text: str) -> Dict[str, Tuple[str, ...]]:
    matched: Dict[str, Tuple[str, ...]] = {}
    for phrase_id, words in _PHRASE_KEYWORDS.items():
        hits = _hits(lower_text, words)
        if hits:
            matched[phrase_id] = hits
    return matched


def _matched_keywords(
    lower_text: str,
    block_matches: Mapping[str, Sequence[str]],
    phrase_matches: Mapping[str, Sequence[str]],
) -> List[str]:
    found: List[str] = []
    for _group, words in _POSE_GROUPS:
        for word in _hits(lower_text, words):
            if word not in found:
                found.append(word)
    for item in LIFE_PRIORITY_INFO:
        for word in block_matches.get(item["id"], ()):
            if word not in found:
                found.append(word)
    for words in phrase_matches.values():
        for word in words:
            if word not in found:
                found.append(word)
    return found


def _row_text(row: Mapping[str, Any], key: str, fallback: str = "") -> str:
    value = row.get(key)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return fallback


def _row_id(row: Mapping[str, Any]) -> str:
    return str(row.get("id") or row.get("phrase_id") or "").strip()


def build_life_first(
    profile: Mapping[str, Any] | None,
    rows: Sequence[Mapping[str, Any]],
    code: str,
    base: str = "en",
) -> Dict[str, Any]:
    """Return the Life First sequence for one target language.

    ``rows`` are language phrase rows.  Every available row id appears once in
    ``phrase_ids``, ordered by life priority.  Profile keywords reorder matched
    life blocks and matched phrases inside a block when the profile is saved.
    Only generic matched keywords are returned; raw profile text is never
    copied into the payload.
    """
    clean_rows: List[Mapping[str, Any]] = [
        row for row in (rows or ()) if isinstance(row, Mapping) and _row_id(row)
    ]
    texts = _profile_texts(profile)
    source = "owner-profile" if texts else "off-grid-default"
    lower = " ".join(texts).casefold()
    groups = _pose_groups(lower)
    block_hits = _block_matches(lower)
    phrase_hits = _phrase_matches(lower)
    matched = _matched_keywords(lower, block_hits, phrase_hits)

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

    # Profile keyword hits bring matching phrases to the front of their block.
    for priority_id, ids in buckets.items():
        if len(ids) > 1 and phrase_hits:
            original = {ident: index for index, ident in enumerate(ids)}
            ids.sort(
                key=lambda ident: (
                    0 if phrase_hits.get(ident) else 1,
                    original[ident],
                )
            )

    power_hit = bool(groups.get("power"))
    water_hit = bool(groups.get("water"))
    reasons: Dict[str, str] = {
        "medical_emergency": LIFE_PRIORITY_INFO[0]["default_reason"],
        "power_water": (
            "Your profile mentions water or power, so this block comes early. "
            "Tier 1 has drinking-water words only; power-system words are listed as a gap."
            if (power_hit or water_hit)
            else LIFE_PRIORITY_INFO[1]["default_reason"]
        ),
        "travel_safety": (
            "Your profile mentions travel, shelter or safety, so these phrases come early."
            if block_hits.get("travel_safety")
            else "Travel and safety come before general curriculum."
        ),
        "food": (
            "Your profile mentions food or cooking, so food words come early."
            if block_hits.get("food")
            else LIFE_PRIORITY_INFO[3]["default_reason"]
        ),
        "people": (
            "Your profile mentions people or community, so help-from-people words come early."
            if block_hits.get("people")
            else "Ask people for help in their language."
        ),
        "region": (
            "Your profile mentions a region, so keep local rules and the emergency number in mind; "
            "Tier 1 has no verified local-rule phrases yet."
            if (profile_region or profile_emergency or block_hits.get("region"))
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
        "travel_safety": (
            "Tier 1 has basic shelter, map and direction words only. Fuel, repair and "
            "lodging phrases need Tier 2."
            if block_hits.get("travel_safety")
            else ""
        ),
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

    item_by_id = {item["id"]: item for item in LIFE_PRIORITY_INFO}
    default_order = [item["id"] for item in LIFE_PRIORITY_INFO]
    # Medical and emergency help always leads.  Other matched life blocks move
    # ahead of unmatched blocks, keeping the default order among equal matches.
    block_order = ["medical_emergency"] + sorted(
        [priority_id for priority_id in default_order if priority_id != "medical_emergency"],
        key=lambda priority_id: (
            0 if block_hits.get(priority_id) else 1,
            default_order.index(priority_id),
        ),
    )

    priorities: List[Dict[str, Any]] = []
    gaps: List[str] = []
    all_ids: List[str] = []
    profile_phrase_ids: List[str] = []
    for priority_id in block_order:
        item = item_by_id[priority_id]
        ids = buckets[priority_id]
        status = "covered" if ids else "gap"
        gap_note = gap_notes.get(priority_id, "")
        # The people and region blocks always explain what Tier 1 cannot cover.
        if priority_id in ("people", "region") and gap_note and gap_note not in gaps:
            gaps.append(gap_note)
        if priority_id == "power_water" and power_hit and gap_note and gap_note not in gaps:
            gaps.append(gap_note)
        if priority_id == "travel_safety" and gap_note and gap_note not in gaps:
            gaps.append(gap_note)
        if status == "gap" and gap_note and gap_note not in gaps:
            gaps.append(gap_note)
        if status == "gap" and not gap_note:
            gap_note = item["default_reason"]
        matched_ids = [ident for ident in ids if phrase_hits.get(ident)]
        profile_phrase_ids.extend(ident for ident in matched_ids if ident not in profile_phrase_ids)
        priorities.append(
            {
                "id": priority_id,
                "label": item["label"],
                "reason": reasons[priority_id],
                "phrase_ids": list(ids),
                "status": status,
                "gap_note": gap_note,
                "matched": bool(block_hits.get(priority_id)),
                "matched_keywords": list(block_hits.get(priority_id, ()))[:8],
                "matched_phrase_ids": matched_ids,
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
        "ordering": "profile" if (block_hits or phrase_hits) else "off-grid-default",
        "priorities": priorities,
        "phrase_ids": all_ids,
        "profile_phrase_ids": profile_phrase_ids,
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
