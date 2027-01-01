"""Language registry for the Language lab: every language is an optional pack.

No language is bundled into a fresh workspace.  Every installed language pack
(see :mod:`offgrid.language_packs`) registers a language; adding a language is
data + registration, not new code.  :func:`build_catalog` returns a
:class:`Catalog` for one workspace.  No model, network or account is used at
runtime.

Each catalog entry has this shape::

    {
        "code": "fr",
        "name": "French",
        "native_name": "Français",
        "direction": "ltr",              # "rtl" for Arabic and Urdu
        "content_status": "starter-set-dictionary-checked",
        "review_note": "...",            # honesty note for the source panel
        "is_core": False,
        "order": 5,
        "tiers_available": [1],
        "tiers": [{"id": 1, "title": "...", "available": True}, ...],
        "phrase_count": 12,
        "missing": 21,
        "pack_format": "offgrid.language-pack/1",
        "pack_version": 1,
    }

English and Spanish phrase pairs from :mod:`offgrid.phrasebook` are reused in
both directions.  Base languages are English plus every installed pack; a
pair is real when every target phrase has a base phrase, partial when only
some do, and architecture-only when none do.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import language_packs, phrasebook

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

_EN_INFO = {
    "code": "en",
    "name": "English",
    "native_name": "English",
    "direction": "ltr",
    "content_status": "phrasebook-source-language",
    "review_note": "English is the source side of the human-written OffGrid phrasebook.",
    "is_core": False,
    "order": 2,
    "tiers_available": [1],
    "tiers": language_packs.tier_status_for([1]),
    "phrase_count": len(phrasebook.PHRASES),
    "missing": 0,
    "pack_format": "",
    "pack_version": 0,
}


def _rows_for(
    code: str,
    targets: Mapping[str, Any],
    *,
    mesh_max_bytes: int = 200,
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for group in GROUPS:
        for item in phrasebook.PHRASES:
            if item["category"] not in group["categories"]:
                continue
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
                "base_text": item["en"],
                "base_language": "en",
            }
            if code == "es":
                row["es"] = target["text"]
            rows.append(row)
    return rows


class Catalog:
    """Registered languages for one workspace (installed optional packs)."""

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

    # -- base -> target pairs --------------------------------------------
    def base_codes(self) -> Tuple[str, ...]:
        """Base languages available: English plus every installed pack."""
        ordered: List[str] = ["en"]
        for code in self.entries:
            if code != "en":
                ordered.append(code)
        return tuple(ordered)

    def base_info(self, base: Any) -> Optional[Dict[str, Any]]:
        key = self._key(base)
        if key == "en":
            return copy.deepcopy(_EN_INFO)
        return self.info(key)

    def _phrasebook_text(self, base: str, phrase_id: str) -> str:
        try:
            item = phrasebook.get_phrase(phrase_id)
        except KeyError:
            return ""
        if base == "en":
            return str(item.get("en") or "")
        if base == "es":
            return str(item.get("es") or "")
        return ""

    def base_text(self, base: Any, phrase_id: Any) -> str:
        """Return the base-language phrase text for one phrase id, or ''."""
        key = self._key(base)
        ident = str(phrase_id or "")
        if key in ("en", "es"):
            return self._phrasebook_text(key, ident)
        rows = self._by_id.get(key)
        if not rows:
            return ""
        row = rows.get(ident)
        if not row:
            return ""
        return str(row.get("target") or "")

    def pair_rows(self, code: Any, base: Any = "en") -> List[Dict[str, Any]]:
        """Return usable target rows for *base* → *code* with base text filled."""
        target = self._key(code)
        base_key = self._key(base) or "en"
        if base_key == target:
            return []
        rows: List[Dict[str, Any]] = []
        for row in self.phrases(target):
            text = self.base_text(base_key, row["id"])
            if not text:
                continue
            item = copy.deepcopy(row)
            item["base_text"] = text
            item["base_language"] = base_key
            item["pair_usable"] = True
            rows.append(item)
        return rows

    def pair_status(self, base: Any, target: Any) -> Dict[str, Any]:
        """Report whether *base* → *target* is real, partial or architecture-only."""
        base_key = self._key(base) or "en"
        target_key = self._key(target)
        base_meta = self.base_info(base_key) or {}
        target_meta = self.info(target_key) or {}
        total = 0
        usable = 0
        missing: List[str] = []
        if self.has(target_key):
            total_rows = self.phrases(target_key)
            total = len(total_rows)
            if base_key == target_key:
                missing = [row["id"] for row in total_rows]
            else:
                for row in total_rows:
                    if self.base_text(base_key, row["id"]):
                        usable += 1
                    else:
                        missing.append(row["id"])
        if base_key == target_key:
            status = "self-pair"
            usable = 0
            note = (
                "Base and target are the same language. Choose a different base "
                "language or add another pack to learn this one."
            )
        elif total and usable == total:
            status = "real"
            note = "Real phrase pairs for every phrase in this pack."
        elif usable > 0:
            status = "partial"
            note = (
                "Real for %d of %d phrases; the rest need verified %s phrases."
                % (usable, total, str(base_meta.get("name") or base_key))
            )
        else:
            status = "architecture-only"
            note = "No verified phrase pairs for this base and target yet."
        return {
            "base": base_key,
            "target": target_key,
            "base_name": str(base_meta.get("name") or base_key),
            "target_name": str(target_meta.get("name") or target_key),
            "status": status,
            "usable": usable,
            "total": total,
            "missing_ids": missing,
            "complete_percent": round(100.0 * usable / total, 1) if total else 0.0,
            "note": note,
        }

    def pair_summary(self) -> List[Dict[str, Any]]:
        """Return base→target status for every installed target and base."""
        pairs: List[Dict[str, Any]] = []
        for base in self.base_codes():
            for target in self.codes():
                if base == target:
                    continue
                pairs.append(self.pair_status(base, target))
        return pairs


def build_catalog(
    workspace_root: Any = None,
    *,
    installed: Optional[Mapping[str, Any]] = None,
    extra_dirs: Optional[Sequence[Any]] = None,
) -> Catalog:
    """Build the catalog for a workspace from installed optional packs."""
    if installed is None:
        installed = (
            language_packs.installed_packs(workspace_root)
            if workspace_root is not None
            else {}
        )
    entries: Dict[str, Dict[str, Any]] = {}
    phrases: Dict[str, List[Dict[str, Any]]] = {}
    ordered = sorted(
        installed.items(),
        key=lambda item: (int(item[1].get("order") or 999), str(item[0])),
    )
    for raw_code, pack in ordered:
        code = str(pack.get("code") or raw_code).strip().lower()
        if not code or code in entries:
            continue
        tiers = pack.get("tiers") if isinstance(pack.get("tiers"), Mapping) else {}
        tier1 = tiers.get("1") if isinstance(tiers.get("1"), Mapping) else {}
        targets = tier1.get("phrases") if isinstance(tier1.get("phrases"), Mapping) else {}
        rows = _rows_for(code, targets)
        statuses = language_packs.tier_status(pack)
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
    "GROUPS",
    "STARTER_PHRASE_IDS",
    "Catalog",
    "build_catalog",
    "language_codes",
    "language_info",
    "missing_phrase_ids",
    "phrase_entry",
]
