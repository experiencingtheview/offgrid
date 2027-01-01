"""Language registry for the Language lab: built-in Spanish plus language packs.

Spanish stays the full 33-phrase course in :mod:`offgrid.phrasebook`.  Every
other language comes from an installed optional pack (see
:mod:`offgrid.language_packs`): adding a language is data + registration, not
new code.  :func:`build_catalog` returns a :class:`Catalog` for one workspace.
No model, network or account is used at runtime.

Each catalog entry has this shape::

    {
        "code": "fr",
        "name": "French",
        "native_name": "Français",
        "direction": "ltr",              # "rtl" for Arabic and Urdu
        "content_status": "starter-set-dictionary-checked",
        "review_note": "...",            # honesty note for the source panel
        "is_core": False,
        "order": 4,
        "tiers_available": [1],
        "tiers": [{"id": 1, "title": "...", "available": True}, ...],
        "phrase_count": 12,
        "missing": 21,
        "pack_format": "offgrid.language-pack/1",
        "pack_version": 1,
    }
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import language_packs, phrasebook

CORE_LANGUAGE = "es"
STARTER_PHRASE_IDS: Tuple[str, ...] = (
    "help",
    "i-need-help",
    "call-ambulance",
    "doctor",
    "hospital",
    "medicine",
    "food",
    "water",
    "lost",
    "careful",
    "do-not-enter",
    "speak-english",
)
GROUPS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "emergency",
        "label": "Emergency help",
        "label_es": "Ayuda de emergencia",
        "categories": ("emergency",),
    },
    {
        "id": "medical",
        "label": "Medical",
        "label_es": "Médico",
        "categories": ("medical",),
    },
    {
        "id": "travel",
        "label": "Travel essentials",
        "label_es": "Viaje esencial",
        "categories": ("water_food", "shelter", "navigation"),
    },
    {
        "id": "safety",
        "label": "Safety",
        "label_es": "Seguridad",
        "categories": ("safety",),
    },
)


def _rows_for(
    code: str,
    targets: Mapping[str, Any],
    *,
    spanish: bool = False,
    mesh_max_bytes: int = 200,
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for group in GROUPS:
        for item in phrasebook.PHRASES:
            if item["category"] not in group["categories"]:
                continue
            if spanish:
                target = {
                    "text": item["es"],
                    "say": item["say"],
                    "note": item["note"],
                }
            else:
                raw = targets.get(item["id"]) if isinstance(targets, Mapping) else None
                if not isinstance(raw, Mapping):
                    continue
                target = {
                    "text": str(raw.get("text") or ""),
                    "say": str(raw.get("say") or ""),
                    "note": str(raw.get("note") or ""),
                }
            if not target["text"] or not target["say"]:
                continue
            encoded = target["text"].encode("utf-8")
            row: Dict[str, Any] = {
                "id": item["id"],
                "phrase_id": item["id"],
                "language": code,
                "en": item["en"],
                "target": target["text"],
                "say": target["say"],
                "note": target["note"],
                "category": item["category"],
                "group": group["id"],
                "group_label": group["label"],
                "group_label_es": group["label_es"],
                "mesh_bytes": len(encoded),
                "mesh_limit_bytes": mesh_max_bytes,
                "mesh_fits": len(encoded) <= mesh_max_bytes,
            }
            if spanish:
                row["es"] = target["text"]
            rows.append(row)
    return rows


def _core_entry() -> Dict[str, Any]:
    return {
        "code": CORE_LANGUAGE,
        "name": "Spanish",
        "native_name": "Español",
        "direction": "ltr",
        "content_status": "phrasebook-reviewed",
        "review_note": "Human-written OffGrid phrasebook, reviewed 2026-12-30.",
        "is_core": True,
        "order": 1,
        "tiers_available": [1],
        "tiers": language_packs.tier_status_for([1]),
        "phrase_count": len(phrasebook.PHRASES),
        "missing": 0,
        "pack_format": "",
        "pack_version": 0,
    }


def _pack_tiers(pack: Mapping[str, Any]) -> List[Dict[str, Any]]:
    tiers = pack.get("tiers") if isinstance(pack.get("tiers"), Mapping) else {}
    statuses = language_packs.tier_status(pack)
    for item in statuses:
        if not item["available"]:
            note = (tiers.get(str(item["id"])) or {}).get("note") or ""
            item["note"] = str(note or language_packs.TIER_UNSHIPPED_NOTE)
    return statuses


class Catalog:
    """Registered languages for one workspace (built-in Spanish + packs)."""

    def __init__(
        self,
        entries: Dict[str, Dict[str, Any]],
        phrases: Dict[str, List[Dict[str, Any]]],
    ) -> None:
        self.entries = entries
        self._phrases = phrases
        self._by_id = {
            code: {row["id"]: row for row in rows} for code, rows in phrases.items()
        }

    @staticmethod
    def _key(code: Any) -> str:
        return str(code or "").strip().lower()

    def codes(self) -> Tuple[str, ...]:
        return tuple(self.entries.keys())

    def has(self, code: Any) -> bool:
        return self._key(code) in self.entries

    def info(self, code: Any) -> Optional[Dict[str, Any]]:
        entry = self.entries.get(self._key(code))
        return copy.deepcopy(entry) if entry is not None else None

    def phrases(self, code: Any) -> List[Dict[str, Any]]:
        key = self._key(code)
        if key not in self._phrases:
            raise KeyError(key)
        return self._phrases[key]

    def phrase_map(self, code: Any) -> Dict[str, Dict[str, Any]]:
        key = self._key(code)
        if key not in self._by_id:
            raise KeyError(key)
        return self._by_id[key]

    def missing_ids(
        self, code: Any, base_ids: Optional[Sequence[str]] = None
    ) -> List[str]:
        key = self._key(code)
        if key not in self._by_id:
            raise KeyError(key)
        ids = (
            tuple(str(item) for item in base_ids)
            if base_ids is not None
            else tuple(str(item["id"]) for item in phrasebook.PHRASES)
        )
        return [phrase_id for phrase_id in ids if phrase_id not in self._by_id[key]]


def build_catalog(
    workspace_root: Any = None,
    *,
    installed: Optional[Mapping[str, Any]] = None,
    extra_dirs: Optional[Sequence[Any]] = None,
) -> Catalog:
    """Build the catalog for a workspace from built-in Spanish + installed packs."""
    if installed is None:
        installed = (
            language_packs.installed_packs(workspace_root)
            if workspace_root is not None
            else {}
        )
    entries: Dict[str, Dict[str, Any]] = {CORE_LANGUAGE: _core_entry()}
    phrases: Dict[str, List[Dict[str, Any]]] = {
        CORE_LANGUAGE: _rows_for(CORE_LANGUAGE, {}, spanish=True)
    }
    ordered = sorted(
        installed.items(),
        key=lambda item: (int(item[1].get("order") or 999), str(item[0])),
    )
    for raw_code, pack in ordered:
        code = str(pack.get("code") or raw_code).strip().lower()
        if not code or code == CORE_LANGUAGE or code in entries:
            continue
        tiers = pack.get("tiers") if isinstance(pack.get("tiers"), Mapping) else {}
        tier1 = tiers.get("1") if isinstance(tiers.get("1"), Mapping) else {}
        targets = tier1.get("phrases") if isinstance(tier1.get("phrases"), Mapping) else {}
        rows = _rows_for(code, targets)
        statuses = _pack_tiers(pack)
        entries[code] = {
            "code": code,
            "name": str(pack.get("name") or code),
            "native_name": str(pack.get("native_name") or ""),
            "direction": str(pack.get("direction") or "ltr"),
            "content_status": str(pack.get("content_status") or ""),
            "review_note": str(pack.get("review_note") or ""),
            "is_core": False,
            "order": int(pack.get("order") or 999),
            "tiers_available": language_packs.tiers_available(pack),
            "tiers": statuses,
            "phrase_count": len(rows),
            "missing": max(0, len(phrasebook.PHRASES) - len(rows)),
            "pack_format": str(pack.get("format") or ""),
            "pack_version": int(pack.get("pack_version") or 0),
        }
        phrases[code] = rows
    return Catalog(entries, phrases)


# -- small compatibility helpers (fresh catalog; no hidden global state) ---
def language_codes(
    workspace_root: Any = None,
    *,
    installed: Optional[Mapping[str, Any]] = None,
    extra_dirs: Optional[Sequence[Any]] = None,
) -> Tuple[str, ...]:
    return build_catalog(
        workspace_root, installed=installed, extra_dirs=extra_dirs
    ).codes()


def language_info(
    code: Any,
    workspace_root: Any = None,
    *,
    installed: Optional[Mapping[str, Any]] = None,
    extra_dirs: Optional[Sequence[Any]] = None,
) -> Optional[Dict[str, Any]]:
    return build_catalog(
        workspace_root, installed=installed, extra_dirs=extra_dirs
    ).info(code)


def phrase_entry(
    code: Any,
    phrase_id: Any,
    workspace_root: Any = None,
    *,
    installed: Optional[Mapping[str, Any]] = None,
    extra_dirs: Optional[Sequence[Any]] = None,
) -> Optional[Dict[str, str]]:
    catalog = build_catalog(
        workspace_root, installed=installed, extra_dirs=extra_dirs
    )
    try:
        row = catalog.phrase_map(code).get(str(phrase_id))
    except KeyError:
        return None
    if row is None:
        return None
    return {"text": row["target"], "say": row["say"], "note": row["note"]}


def missing_phrase_ids(
    code: Any,
    base_ids: Optional[Sequence[str]] = None,
    workspace_root: Any = None,
    *,
    installed: Optional[Mapping[str, Any]] = None,
    extra_dirs: Optional[Sequence[Any]] = None,
) -> List[str]:
    catalog = build_catalog(
        workspace_root, installed=installed, extra_dirs=extra_dirs
    )
    try:
        return catalog.missing_ids(code, base_ids)
    except KeyError:
        return []


__all__ = [
    "CORE_LANGUAGE",
    "GROUPS",
    "STARTER_PHRASE_IDS",
    "Catalog",
    "build_catalog",
    "language_codes",
    "language_info",
    "missing_phrase_ids",
    "phrase_entry",
]
