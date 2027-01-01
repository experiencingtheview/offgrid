"""Language registry and starter phrase translations for the Language lab.

Spanish stays the full 33-phrase course in :mod:`offgrid.phrasebook`.  Other
languages get an honest starter set: only the base phrase ids with a checked
translation are listed here, and every missing phrase is reported as a
coverage gap.  The text is local data only; no model, network or account is
used at runtime.

Each language entry has this shape::

    {
        "code": "fr",
        "name": "French",
        "native_name": "Français",
        "direction": "ltr",              # "rtl" for Arabic and Urdu
        "content_status": "starter-set-dictionary-checked",
        "review_note": "...",            # honesty note for the source panel
        "phrases": {
            "help": {"text": "...", "say": "...", "note": "..."},
            ...
        },
    }
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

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

LANGUAGES: Tuple[Dict[str, Any], ...] = (
    {
        "code": "es",
        "name": "Spanish",
        "native_name": "Español",
        "direction": "ltr",
        "content_status": "phrasebook-reviewed",
        "review_note": "Human-written OffGrid phrasebook, reviewed 2026-12-30.",
        "phrases": {},
    },
    {'code': 'zh',
     'name': 'Mandarin Chinese',
     'native_name': '中文',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Mandarin Chinese starter set checked against dictionaries and reference guides. Not '
                    'reviewed by a native speaker; voice playback, speech recognition and model translation are '
                    'unverified roadmap items.',
     'phrases': {'help': {'text': '救命！', 'say': 'jyoh-ming'},
                 'i-need-help': {'text': '我需要帮助。', 'say': 'woh shyoo-yow bahng-joo'},
                 'call-ambulance': {'text': '叫救护车。', 'say': 'jyow jyoh-hoo-chuh'},
                 'doctor': {'text': '我需要医生。', 'say': 'woh shyoo-yow ee-shung'},
                 'hospital': {'text': '医院在哪里？', 'say': 'ee-ywen dzai nah-lee'},
                 'medicine': {'text': '我需要药。', 'say': 'woh shyoo-yow yow'},
                 'food': {'text': '我需要食物。', 'say': 'woh shyoo-yow shir-woo'},
                 'water': {'text': '哪里可以找到饮用水？', 'say': 'nah-lee kuh-yee jow-dow yeen-yong-shway'},
                 'lost': {'text': '我迷路了。', 'say': 'woh mee-loo luh'},
                 'careful': {'text': '小心！', 'say': 'shyow-shin'},
                 'do-not-enter': {'text': '不要进入。', 'say': 'boo-yow jeen-roo'},
                 'speak-english': {'text': '你会说英语吗？', 'say': 'nee hway shwaw ying-yoo mah'}}},
)

_BY_CODE: Dict[str, Dict[str, Any]] = {item["code"]: item for item in LANGUAGES}


def language_codes() -> Tuple[str, ...]:
    """Return the language codes in course order."""
    return tuple(item["code"] for item in LANGUAGES)


def language_info(code: Any) -> Optional[Dict[str, Any]]:
    """Return one language entry by code, or None for an unknown code."""
    key = str(code or "").strip().lower()
    return _BY_CODE.get(key)


def phrase_entry(code: Any, phrase_id: Any) -> Optional[Dict[str, str]]:
    """Return one starter phrase for a language, or None when not covered."""
    info = language_info(code)
    if not info:
        return None
    entry = (info.get("phrases") or {}).get(str(phrase_id or ""))
    if not isinstance(entry, dict):
        return None
    text = str(entry.get("text") or "").strip()
    say = str(entry.get("say") or "").strip()
    if not text or not say:
        return None
    return {
        "text": text,
        "say": say,
        "note": str(entry.get("note") or "").strip(),
    }


def missing_phrase_ids(code: Any, base_ids: Tuple[str, ...]) -> List[str]:
    """Return base phrase ids that have no checked starter translation."""
    info = language_info(code)
    if not info:
        return list(base_ids)
    if info["code"] == "es":
        return []
    phrases = info.get("phrases") or {}
    missing: List[str] = []
    for phrase_id in base_ids:
        entry = phrases.get(phrase_id)
        if not isinstance(entry, dict):
            missing.append(phrase_id)
            continue
        if not str(entry.get("text") or "").strip() or not str(entry.get("say") or "").strip():
            missing.append(phrase_id)
    return missing


__all__ = [
    "LANGUAGES",
    "STARTER_PHRASE_IDS",
    "language_codes",
    "language_info",
    "missing_phrase_ids",
    "phrase_entry",
]
