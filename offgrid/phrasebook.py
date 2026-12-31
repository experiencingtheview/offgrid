"""Offline emergency phrasebook with Spanish first.

Short English and Spanish phrases for emergencies, medical help, water and
food, shelter, navigation and safety.  The text is written and reviewed for
OffGrid; it needs no model, no account, no network and no telemetry.  The
pronunciation guide is a rough aid for English speakers.  When a local
Spanish voice is installed, OffGrid can read the Spanish phrase aloud.

This is a phrasebook, not a translator and not medical or legal advice.
Follow local emergency numbers and local rules.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

PHRASEBOOK_VERSION = 1
REVIEWED_AT = "2026-12-30"
SPANISH_LOCALE = "es"
SAFETY_LINE = (
    "Use the local emergency number for your area. This phrasebook is a "
    "communication aid only, not medical, legal or rescue advice."
)

CATEGORIES: Tuple[Dict[str, str], ...] = (
    {"id": "emergency", "en": "Emergency help", "es": "Ayuda de emergencia"},
    {"id": "medical", "en": "Medical", "es": "Médico"},
    {"id": "water_food", "en": "Water and food", "es": "Agua y comida"},
    {"id": "shelter", "en": "Shelter", "es": "Refugio"},
    {"id": "navigation", "en": "Navigation", "es": "Navegación"},
    {"id": "safety", "en": "Safety", "es": "Seguridad"},
)


def _p(
    ident: str,
    category: str,
    en: str,
    es: str,
    say: str,
    note: str = "",
) -> Dict[str, str]:
    return {
        "id": ident,
        "category": category,
        "en": en,
        "es": es,
        "say": say,
        "note": note,
    }


PHRASES: Tuple[Dict[str, str], ...] = (
    _p("help", "emergency", "Help!", "¡Ayuda!", "ah-YOO-dah"),
    _p(
        "emergency",
        "emergency",
        "It is an emergency.",
        "Es una emergencia.",
        "ehs OO-nah eh-mehr-HEN-see-ah",
    ),
    _p(
        "call-police",
        "emergency",
        "Call the police.",
        "Llame a la policía.",
        "YAH-meh ah lah poh-lee-SEE-ah",
    ),
    _p(
        "call-ambulance",
        "emergency",
        "Call an ambulance.",
        "Llame a una ambulancia.",
        "YAH-meh ah OO-nah ahm-boo-LAHN-see-ah",
    ),
    _p(
        "call-fire",
        "emergency",
        "Call the fire department.",
        "Llame a los bomberos.",
        "YAH-meh ah lohs bohm-BEH-rohs",
    ),
    _p(
        "i-need-help",
        "emergency",
        "I need help.",
        "Necesito ayuda.",
        "neh-seh-SEE-toh ah-YOO-dah",
    ),
    _p(
        "accident",
        "emergency",
        "There is an accident.",
        "Hay un accidente.",
        "eye oon ahk-see-DEHN-teh",
    ),
    _p(
        "stay-with-me",
        "emergency",
        "Please stay with me.",
        "Por favor, quédese conmigo.",
        "por fah-BOR, KEH-deh-seh kohn-MEE-goh",
    ),
    _p(
        "hurt",
        "medical",
        "I am hurt.",
        "Estoy herido.",
        "ehs-TOY eh-REE-doh",
        "Say herida if you are female.",
    ),
    _p(
        "chest-pain",
        "medical",
        "I have chest pain.",
        "Tengo dolor en el pecho.",
        "TEHN-goh doh-LOR ehn ehl PEH-choh",
    ),
    _p(
        "cannot-breathe",
        "medical",
        "I cannot breathe well.",
        "No puedo respirar bien.",
        "noh PWEH-doh rehs-pee-RAR byehn",
    ),
    _p(
        "allergic-penicillin",
        "medical",
        "I am allergic to penicillin.",
        "Soy alérgico a la penicilina.",
        "soy ah-LEHR-hee-koh ah lah peh-nee-see-LEE-nah",
        "Say alérgica if you are female.",
    ),
    _p(
        "medicine",
        "medical",
        "I need medicine.",
        "Necesito medicina.",
        "neh-seh-SEE-toh meh-dee-SEE-nah",
    ),
    _p(
        "hospital",
        "medical",
        "Where is the hospital?",
        "¿Dónde está el hospital?",
        "DOHN-deh ehs-TAH ehl ohs-pee-TAHL",
    ),
    _p(
        "doctor",
        "medical",
        "I need a doctor.",
        "Necesito un médico.",
        "neh-seh-SEE-toh oon MEH-dee-koh",
    ),
    _p(
        "water",
        "water_food",
        "Where can I get drinking water?",
        "¿Dónde puedo conseguir agua potable?",
        "DOHN-deh PWEH-doh kohn-seh-GEER AH-gwah poh-TAH-bleh",
    ),
    _p(
        "unsafe-water",
        "water_food",
        "This water is not safe to drink.",
        "Esta agua no es segura para beber.",
        "EHS-tah AH-gwah noh ehs seh-GOO-rah PAH-rah beh-BEHR",
    ),
    _p("food", "water_food", "I need food.", "Necesito comida.", "neh-seh-SEE-toh koh-MEE-dah"),
    _p(
        "cannot-eat",
        "water_food",
        "I cannot eat this food.",
        "No puedo comer esta comida.",
        "noh PWEH-doh koh-MEHR EHS-tah koh-MEE-dah",
    ),
    _p("shelter", "shelter", "I need shelter.", "Necesito refugio.", "neh-seh-SEE-toh reh-FOO-hyoh"),
    _p(
        "sleep",
        "shelter",
        "Where can we sleep tonight?",
        "¿Dónde podemos dormir esta noche?",
        "DOHN-deh poh-DEH-mohs dor-MEER EHS-tah NOH-cheh",
    ),
    _p("cold", "shelter", "It is too cold.", "Hace demasiado frío.", "AH-seh deh-mah-SYAH-doh FREE-oh"),
    _p(
        "safe-place",
        "shelter",
        "Is this place safe?",
        "¿Es seguro este lugar?",
        "ehs seh-GOO-roh EHS-teh loo-GAR",
    ),
    _p(
        "lost",
        "navigation",
        "I am lost.",
        "Estoy perdido.",
        "ehs-TOY pehr-DEE-doh",
        "Say perdida if you are female.",
    ),
    _p(
        "nearest-town",
        "navigation",
        "Where is the nearest town?",
        "¿Dónde está el pueblo más cercano?",
        "DOHN-deh ehs-TAH ehl PWEH-bloh mahs sehr-KAH-noh",
    ),
    _p(
        "show-map",
        "navigation",
        "Please show me on the map.",
        "Por favor, muéstreme en el mapa.",
        "por fah-BOR, MWEHS-treh-meh ehn ehl MAH-pah",
    ),
    _p(
        "road-north",
        "navigation",
        "Which road goes north?",
        "¿Qué camino va al norte?",
        "keh kah-MEE-noh bah ahl NOR-teh",
    ),
    _p("fire", "safety", "There is a fire.", "Hay un incendio.", "eye oon een-SEHN-dyoh"),
    _p(
        "building-unsafe",
        "safety",
        "The building is not safe.",
        "El edificio no es seguro.",
        "ehl eh-DEE-fee-syoh noh ehs seh-GOO-roh",
    ),
    _p("do-not-enter", "safety", "Do not enter.", "No entre.", "noh EHN-treh"),
    _p("careful", "safety", "Careful!", "¡Cuidado!", "kwee-DAH-doh"),
    _p(
        "do-not-understand",
        "safety",
        "I do not understand.",
        "No entiendo.",
        "noh ehn-TYEHN-doh",
    ),
    _p(
        "speak-english",
        "safety",
        "Do you speak English?",
        "¿Habla inglés?",
        "AH-blah een-GLEHS",
    ),
)

_BY_ID = {item["id"]: item for item in PHRASES}
_CATEGORY_BY_ID = {item["id"]: item for item in CATEGORIES}


def _fold(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text.casefold()).strip()


def categories(locale: str = "es") -> List[Dict[str, Any]]:
    """Return phrasebook categories with localized labels and counts."""
    use_es = str(locale or "es").lower().startswith("es")
    counts: Dict[str, int] = {}
    for item in PHRASES:
        counts[item["category"]] = counts.get(item["category"], 0) + 1
    return [
        {
            "id": item["id"],
            "label": item["es"] if use_es else item["en"],
            "label_en": item["en"],
            "count": counts.get(item["id"], 0),
        }
        for item in CATEGORIES
    ]


def get_phrase(phrase_id: Any) -> Dict[str, str]:
    """Return one phrase by id, or raise ``KeyError``."""
    key = str(phrase_id or "").strip()
    if key not in _BY_ID:
        raise KeyError("unknown phrase id")
    return dict(_BY_ID[key])


def search_phrases(query: Any = "", *, category: str = "", locale: str = "es") -> List[Dict[str, Any]]:
    """Find phrases by English, Spanish, pronunciation or category name."""
    wanted = _fold(query)
    wanted_category = str(category or "").strip().lower()
    use_es = str(locale or "es").lower().startswith("es")
    matches: List[Dict[str, Any]] = []
    for item in PHRASES:
        if wanted_category and item["category"] != wanted_category:
            continue
        category_label = _CATEGORY_BY_ID[item["category"]]["es" if use_es else "en"]
        haystack = _fold(
            " ".join((item["en"], item["es"], item["say"], item["note"], category_label))
        )
        if wanted and wanted not in haystack:
            continue
        row = dict(item)
        row["category_label"] = category_label
        matches.append(row)
    return matches


def payload(locale: str = "es", *, category: str = "", query: str = "") -> Dict[str, Any]:
    """Return the phrasebook payload for the phone Field page and Studio."""
    use_es = str(locale or "es").lower().startswith("es")
    rows = search_phrases(query, category=category, locale="es" if use_es else "en")
    return {
        "ok": True,
        "version": PHRASEBOOK_VERSION,
        "reviewed_at": REVIEWED_AT,
        "locale": "es" if use_es else "en",
        "spanish_first": True,
        "categories": categories("es" if use_es else "en"),
        "phrases": rows,
        "count": len(rows),
        "total": len(PHRASES),
        "safety_line": SAFETY_LINE,
        "privacy": "Offline text. No account, cloud service or telemetry.",
        "pronunciation_note": (
            "The pronunciation guide is a rough aid for English speakers. "
            "When a local Spanish voice is installed, read the Spanish phrase aloud."
        ),
    }


def speak_text(phrase_id: Any, locale: str = "es") -> str:
    """Return the text to read aloud for one phrase."""
    item = get_phrase(phrase_id)
    return item["es"] if str(locale or "es").lower().startswith("es") else item["en"]


def accuracy_report(phrases: Optional[Sequence[Mapping[str, Any]]] = None) -> Dict[str, Any]:
    """Check the phrasebook pairs and their lookup paths.

    This is a structural, lookup and round-trip check of human-written pairs.
    It calls the real ``get_phrase``, ``speak_text`` and ``search_phrases``
    functions.  It does not machine-translate, and it is not an independent
    language review.
    """
    rows = list(PHRASES if phrases is None else phrases)
    failures: List[Dict[str, str]] = []
    seen_ids: set[str] = set()
    seen_en: set[str] = set()
    seen_es: set[str] = set()
    category_ids = {item["id"] for item in CATEGORIES}
    counts = {
        "unique_ids": 0,
        "known_category": 0,
        "english_present": 0,
        "spanish_present": 0,
        "pronunciation_present": 0,
        "languages_differ": 0,
        "search_roundtrip": 0,
    }

    def note(ident: str, problem: str) -> None:
        failures.append({"id": ident or "?", "problem": problem})

    for row in rows:
        ident = str(row.get("id") or "").strip()
        if not re.fullmatch(r"[a-z0-9-]+", ident):
            note(ident, "id must use lowercase letters, digits and hyphens")
        elif ident in seen_ids:
            note(ident, "duplicate id")
        else:
            seen_ids.add(ident)
            counts["unique_ids"] += 1
        if str(row.get("category") or "") not in category_ids:
            note(ident, "unknown category")
        else:
            counts["known_category"] += 1
        en = str(row.get("en") or "").strip()
        es = str(row.get("es") or "").strip()
        say = str(row.get("say") or "").strip()
        note_text = str(row.get("note") or "")
        if not en or "\ufffd" in en or "<" in en or ">" in en:
            note(ident, "English text is empty or has unsafe characters")
        elif _fold(en) in seen_en:
            note(ident, "duplicate English text")
        else:
            seen_en.add(_fold(en))
            counts["english_present"] += 1
        if not es or "\ufffd" in es or "<" in es or ">" in es:
            note(ident, "Spanish text is empty or has unsafe characters")
        elif _fold(es) in seen_es:
            note(ident, "duplicate Spanish text")
        else:
            seen_es.add(_fold(es))
            counts["spanish_present"] += 1
        if not say or any(ch.isdigit() for ch in say):
            note(ident, "pronunciation guide is missing or has digits")
        else:
            counts["pronunciation_present"] += 1
        if en and es and _fold(en) != _fold(es):
            counts["languages_differ"] += 1
        else:
            note(ident, "English and Spanish text are the same")
        category_label = _CATEGORY_BY_ID.get(str(row.get("category") or ""))
        if category_label is not None and en and es:
            # Use the real lookup, read-aloud and search paths so this check
            # can fail when an entry is missing or does not round-trip.
            try:
                stored = get_phrase(ident)
                spoke_en = speak_text(ident, "en")
                spoke_es = speak_text(ident, "es")
                found_en = {item["id"] for item in search_phrases(en, locale="en")}
                found_es = {item["id"] for item in search_phrases(es, locale="es")}
                roundtrip = (
                    stored.get("en") == en
                    and stored.get("es") == es
                    and spoke_en == en
                    and spoke_es == es
                    and ident in found_en
                    and ident in found_es
                )
            except KeyError:
                roundtrip = False
            if roundtrip:
                counts["search_roundtrip"] += 1
            else:
                note(ident, "phrase does not round-trip through lookup, speech and search")

    total_checks = len(rows) * len(counts)
    passed_checks = sum(int(value) for value in counts.values())
    return {
        "ok": not failures and passed_checks == total_checks and bool(rows),
        "reviewed_at": REVIEWED_AT,
        "phrases": len(rows),
        "total_checks": total_checks,
        "passed_checks": passed_checks,
        "checks": counts,
        "failures": failures,
        "scope": (
            "Structural and round-trip checks of human-written pairs. "
            "Not a model check and not an independent language review."
        ),
    }


__all__ = [
    "CATEGORIES",
    "PHRASEBOOK_VERSION",
    "PHRASES",
    "REVIEWED_AT",
    "SAFETY_LINE",
    "accuracy_report",
    "categories",
    "get_phrase",
    "payload",
    "search_phrases",
    "speak_text",
]
