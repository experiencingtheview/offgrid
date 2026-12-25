"""Offline Spanish and English phrasebook with local speech only.

This module is a small, hand-checked phrasebook for emergencies, medical needs
and mechanical trouble.  It works in both directions (English to Spanish and
Spanish to English) and keeps everything on this machine:

* phrase cards are built in, so no download or account is needed;
* speech output asks the existing local voice engine (``offgrid.voice``) and
  says plainly when no local voice is installed;
* speech input only runs through a local recognizer callback that the caller
  supplies.  With no recognizer, OffGrid says so and records no audio.

This is a phrasebook, not a translator for arbitrary text and not medical or
legal advice.  For an emergency, call local emergency services and follow the
dispatcher's instructions.
"""

from __future__ import annotations

import argparse
import json
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

CATEGORIES: Tuple[str, ...] = ("emergency", "medical", "mechanical")
LANGUAGES: Tuple[str, ...] = ("en", "es")

DISCLAIMER = (
    "General phrases only. This is not medical or legal advice. For an "
    "emergency, call local emergency services and follow the dispatcher's "
    "instructions."
)

CALL_FIRST_NOTE = (
    "Call local emergency services first and follow the dispatcher's "
    "instructions. Use this phrase only to help the conversation."
)

NO_ENGINE_NOTE = (
    "Local speech input is not set up. No audio was recorded and no audio was "
    "sent anywhere."
)


class TranslatorError(ValueError):
    """A phrasebook request was empty or outside the allowed choices."""


def _clean(value: Any, limit: int = 400) -> str:
    text = "" if value is None else str(value)
    return " ".join(text.split())[:limit]


def _norm(text: Any) -> str:
    lowered = str(text or "").lower()
    lowered = re.sub(r"[^a-z0-9áéíóúüñ¿¡]+", " ", lowered)
    return " ".join(lowered.split())


# Curated bilingual cards.  Spanish uses neutral wording that is widely
# understood; each card carries a short usage or safety note.
PHRASES: Tuple[Dict[str, str], ...] = (
    # ------------------------------------------------------------------
    # Emergency (8)
    # ------------------------------------------------------------------
    {
        "id": "call-ambulance",
        "category": "emergency",
        "en": "Call an ambulance.",
        "es": "Llame a una ambulancia.",
        "note": CALL_FIRST_NOTE,
    },
    {
        "id": "need-help",
        "category": "emergency",
        "en": "I need help.",
        "es": "Necesito ayuda.",
        "note": CALL_FIRST_NOTE,
    },
    {
        "id": "call-police",
        "category": "emergency",
        "en": "Call the police.",
        "es": "Llame a la policía.",
        "note": CALL_FIRST_NOTE,
    },
    {
        "id": "there-is-a-fire",
        "category": "emergency",
        "en": "There is a fire. Everyone get out.",
        "es": "Hay un incendio. Salgan todos.",
        "note": (
            "Get people away from the fire first, then call local emergency "
            "services. Do not go back inside for belongings."
        ),
    },
    {
        "id": "i-am-lost",
        "category": "emergency",
        "en": "I am lost. Please help me.",
        "es": "Estoy perdido. Por favor, ayúdeme.",
        "note": (
            "Use the feminine form 'perdida' when the speaker is a woman. "
            "Call local emergency services first if you are in danger, and "
            "stay in a safe, visible place while you wait for help."
        ),
    },
    {
        "id": "my-location-is",
        "category": "emergency",
        "en": "My location is: ",
        "es": "Mi ubicación es: ",
        "note": (
            "Say the place or share your map pin, then give landmarks. "
            "Call local emergency services first."
        ),
    },
    {
        "id": "nearest-hospital",
        "category": "emergency",
        "en": "Where is the nearest hospital?",
        "es": "¿Dónde está el hospital más cercano?",
        "note": (
            "For a life-threatening emergency, call local emergency services "
            "instead of driving yourself."
        ),
    },
    {
        "id": "not-a-drill",
        "category": "emergency",
        "en": "This is an emergency, not a drill.",
        "es": "Esta es una emergencia, no es un simulacro.",
        "note": CALL_FIRST_NOTE,
    },
    # ------------------------------------------------------------------
    # Medical (8)
    # ------------------------------------------------------------------
    {
        "id": "where-does-it-hurt",
        "category": "medical",
        "en": "Where does it hurt?",
        "es": "¿Dónde le duele?",
        "note": CALL_FIRST_NOTE,
    },
    {
        "id": "allergic-to",
        "category": "medical",
        "en": "I am allergic to:",
        "es": "Soy alérgico a:",
        "note": (
            "Use 'alérgica' when the speaker is a woman. For a severe "
            "reaction, call local emergency services now."
        ),
    },
    {
        "id": "take-this-medicine",
        "category": "medical",
        "en": "I take this medicine:",
        "es": "Tomo este medicamento:",
        "note": (
            "Show the medicine label or health record. Do not give medicine "
            "that was not prescribed for the person; call emergency services "
            "for advice."
        ),
    },
    {
        "id": "diabetic",
        "category": "medical",
        "en": "I am diabetic.",
        "es": "Soy diabético.",
        "note": (
            "Use 'diabética' when the speaker is a woman. Tell responders "
            "about low blood sugar symptoms and call emergency services for "
            "confusion or fainting."
        ),
    },
    {
        "id": "chest-pain",
        "category": "medical",
        "en": "I have chest pain.",
        "es": "Tengo dolor en el pecho.",
        "note": (
            "Chest pain can be an emergency. Call local emergency services "
            "now and follow the dispatcher's instructions."
        ),
    },
    {
        "id": "feel-dizzy",
        "category": "medical",
        "en": "I feel dizzy.",
        "es": "Me siento mareado.",
        "note": (
            "Use 'mareada' when the speaker is a woman. Sit or lie down and "
            "call emergency services if the person faints or cannot stay awake."
        ),
    },
    {
        "id": "need-doctor",
        "category": "medical",
        "en": "I need a doctor.",
        "es": "Necesito un médico.",
        "note": CALL_FIRST_NOTE,
    },
    {
        "id": "breathing-is-hard",
        "category": "medical",
        "en": "It is hard to breathe.",
        "es": "Me cuesta respirar.",
        "note": (
            "Trouble breathing is an emergency. Call local emergency services "
            "now and stay with the person."
        ),
    },
    # ------------------------------------------------------------------
    # Mechanical (8)
    # ------------------------------------------------------------------
    {
        "id": "engine-wont-start",
        "category": "mechanical",
        "en": "The engine will not start.",
        "es": "El motor no arranca.",
        "note": (
            "Do not open a fuel system or work near a hot engine. Keep sparks "
            "and flames away and use a qualified mechanic for fuel leaks."
        ),
    },
    {
        "id": "flat-tire",
        "category": "mechanical",
        "en": "The tire is flat.",
        "es": "El neumático está desinflado.",
        "note": (
            "Move off the road only if it is safe. Set the parking brake, use "
            "a warning triangle or hazard lights, and stay clear of traffic."
        ),
    },
    {
        "id": "need-mechanic",
        "category": "mechanical",
        "en": "I need a mechanic.",
        "es": "Necesito un mecánico.",
        "note": (
            "Tell the mechanic the vehicle make, model, year and where it is "
            "parked. Do not crawl under a vehicle held up only by a jack."
        ),
    },
    {
        "id": "battery-is-dead",
        "category": "mechanical",
        "en": "The battery is dead.",
        "es": "La batería está descargada.",
        "note": (
            "A battery can make flammable gas; keep sparks and flames away. "
            "Wear eye protection and follow the manual for jump starting."
        ),
    },
    {
        "id": "fuel-leak",
        "category": "mechanical",
        "en": "There is a fuel leak.",
        "es": "Hay una fuga de combustible.",
        "note": (
            "Keep people away, stop the engine, and keep sparks, flames and "
            "hot surfaces away. Call emergency services and a mechanic; do "
            "not try to repair a fuel leak by the road."
        ),
    },
    {
        "id": "overheating",
        "category": "mechanical",
        "en": "The engine is overheating.",
        "es": "El motor se está sobrecalentando.",
        "note": (
            "Stop safely and shut off the engine. Do not open a hot radiator "
            "cap; let it cool first and keep hands away from moving parts."
        ),
    },
    {
        "id": "loose-belt",
        "category": "mechanical",
        "en": "The belt is loose.",
        "es": "La correa está floja.",
        "note": (
            "Stop the engine and remove the key before checking a belt. Keep "
            "loose clothing and hair away from pulleys and moving parts."
        ),
    },
    {
        "id": "need-tow",
        "category": "mechanical",
        "en": "I need a tow truck.",
        "es": "Necesito una grúa.",
        "note": (
            "Wait in a safe place away from traffic. Do not stand on a road "
            "shoulder; use hazard lights and a warning triangle if you have one."
        ),
    },
)

_BY_ID: Dict[str, Dict[str, str]] = {card["id"]: dict(card) for card in PHRASES}


def _check_lang(lang: Any) -> str:
    value = str(lang or "en").strip().lower()
    if value not in LANGUAGES:
        raise TranslatorError("language must be 'en' or 'es'")
    return value


def _check_category(category: Any) -> str:
    value = str(category or "").strip().lower()
    if value and value not in CATEGORIES:
        raise TranslatorError(
            "category must be emergency, medical or mechanical"
        )
    return value


def _public(card: Dict[str, str], lang: str) -> Dict[str, str]:
    row = dict(card)
    row["text"] = card[lang]
    return row


def cards(category: str = "", lang: str = "en") -> List[Dict[str, str]]:
    """Return phrase cards filtered by category, with text in *lang*."""
    use_lang = _check_lang(lang)
    use_category = _check_category(category)
    out: List[Dict[str, str]] = []
    for card in PHRASES:
        if use_category and card["category"] != use_category:
            continue
        out.append(_public(card, use_lang))
    return out


def find(phrase_id: Any) -> Dict[str, str]:
    """Return one card by id, with both languages and a copy of the record."""
    key = _clean(phrase_id, 80).lower()
    if not key or key not in _BY_ID:
        raise TranslatorError(f"no phrase card with id: {key or '(empty)'}")
    return dict(_BY_ID[key])


def search(text: Any, lang: str = "en") -> List[Dict[str, str]]:
    """Search both English and Spanish text, case-insensitive."""
    use_lang = _check_lang(lang)
    needle = _norm(text)
    if not needle:
        raise TranslatorError("search text cannot be empty")
    hits: List[Dict[str, str]] = []
    for card in PHRASES:
        if needle in _norm(card["en"]) or needle in _norm(card["es"]):
            hits.append(_public(card, use_lang))
    return hits


def translate(text: Any, source: str = "en") -> Optional[Dict[str, str]]:
    """Look up an exact phrase in *source* and return the other language."""
    use_source = _check_lang(source)
    target_lang = "es" if use_source == "en" else "en"
    needle = _norm(text)
    if not needle:
        return None
    for card in PHRASES:
        if _norm(card[use_source]) == needle:
            row = dict(card)
            row["source_lang"] = use_source
            row["target_lang"] = target_lang
            row["source_text"] = card[use_source]
            row["translation"] = card[target_lang]
            row["text"] = card[target_lang]
            row["matched_lang"] = use_source
            return row
    return None


def _default_speaker(text: str, voice: str = "") -> Tuple[bool, str]:
    # Imported lazily so importing the phrasebook never starts audio code.
    from .voice import speak as local_speak

    try:
        return local_speak(text, voice)  # type: ignore[misc]
    except TypeError:
        return local_speak(text)


def speak(
    phrase_or_id: Any,
    lang: str = "es",
    speaker: Optional[Callable[..., Any]] = None,
    voice: str = "",
) -> Dict[str, Any]:
    """Speak a card id or raw phrase through a local speaker only."""
    use_lang = _check_lang(lang)
    raw = _clean(phrase_or_id, 400)
    if not raw:
        raise TranslatorError("nothing to say")
    card: Optional[Dict[str, str]] = _BY_ID.get(raw.lower())
    text = card[use_lang] if card else raw
    use_speaker = speaker or _default_speaker
    ok = False
    message = ""
    try:
        try:
            result = use_speaker(text, voice)
        except TypeError:
            result = use_speaker(text)
    except Exception as exc:  # noqa: BLE001 - keep the phrasebook usable
        return {
            "ok": False,
            "text": text,
            "message": f"The local speaker could not be used: {exc}",
            "local_only": True,
            "engine": "local",
            "phrase_id": card["id"] if card else "",
        }
    if isinstance(result, Mapping):  # type: ignore[arg-type]
        ok = bool(result.get("ok", result.get("spoken", False)))
        message = _clean(result.get("message", ""), 300)
    elif isinstance(result, (tuple, list)):
        if len(result) >= 2:
            ok = bool(result[0])
            message = _clean(result[1], 300)
        elif len(result) == 1:
            ok = bool(result[0])
    else:
        ok = bool(result)
        message = _clean(result, 300) if isinstance(result, str) else ""
    if ok and not message:
        message = "Spoken with the local speaker."
    if not ok and not message:
        message = "The local speaker did not work."
    return {
        "ok": ok,
        "text": text,
        "message": message,
        "local_only": True,
        "engine": "local",
        "phrase_id": card["id"] if card else "",
    }


def listen(
    recognizer: Optional[Callable[..., Any]] = None,
    lang: str = "es",
    seconds: float = 6.0,
) -> Dict[str, Any]:
    """Recognize one phrase with a local callback, then match it to a card.

    There is no built-in speech recognizer here.  With no callback OffGrid
    reports that local speech input is not set up and records no audio.
    """
    use_lang = _check_lang(lang)
    if recognizer is None:
        return {
            "ok": False,
            "transcript": "",
            "matched_card": None,
            "message": NO_ENGINE_NOTE,
            "local_only": True,
        }
    try:
        try:
            result = recognizer(seconds=seconds)
        except TypeError:
            result = recognizer()
    except Exception as exc:  # noqa: BLE001 - stay usable if a callback fails
        return {
            "ok": False,
            "transcript": "",
            "matched_card": None,
            "message": f"The local recognizer could not be used: {exc}",
            "local_only": True,
        }
    transcript = ""
    message = ""
    ok = False
    if isinstance(result, str):
        transcript = _clean(result, 400)
        ok = bool(transcript)
    elif isinstance(result, (tuple, list)) and result:
        if len(result) >= 3:
            ok = bool(result[0])
            transcript = _clean(result[1], 400)
            message = _clean(result[2], 300)
        elif len(result) == 2:
            ok = bool(result[0])
            transcript = _clean(result[1], 400)
        else:
            transcript = _clean(result[0], 400)
            ok = bool(transcript)
    elif isinstance(result, Mapping):  # type: ignore[arg-type]
        ok = bool(result.get("ok", False))
        transcript = _clean(result.get("text", result.get("transcript", "")), 400)
        message = _clean(result.get("message", ""), 300)
    if not ok or not transcript:
        return {
            "ok": False,
            "transcript": transcript,
            "matched_card": None,
            "message": message or "No speech was recognized. No audio left this machine.",
            "local_only": True,
        }
    other = "en" if use_lang == "es" else "es"
    matched = translate(transcript, source=use_lang) or translate(transcript, source=other)
    card = None
    if matched is not None:
        card = dict(matched)
        card["translation"] = matched[other if matched["matched_lang"] == use_lang else use_lang]
        card["text"] = card["translation"]
    reply = (
        f"Matched card: {card['id']}."
        if card is not None
        else "No saved card matches that phrase. Try list or search."
    )
    if message:
        reply = f"{reply} ({message})"
    return {
        "ok": True,
        "transcript": transcript,
        "matched_card": card,
        "message": reply,
        "local_only": True,
    }


def disclaimer() -> str:
    """Return the plain disclaimer for the phrasebook."""
    return DISCLAIMER


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=[
            "list",
            "show",
            "search",
            "translate",
            "categories",
            "say",
            "listen",
        ],
        help="list, show, search, translate, categories, say or listen",
    )
    parser.add_argument(
        "value", nargs="?", default="", help="card id or phrase text"
    )
    parser.add_argument(
        "--category",
        default="",
        choices=["", "emergency", "medical", "mechanical"],
        help="filter list by category",
    )
    parser.add_argument(
        "--lang",
        default="en",
        choices=["en", "es"],
        help="language for output or speech (default en)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--workspace", default=".", help="workspace folder (accepted and ignored)"
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _format_card(card: Dict[str, Any]) -> str:
    lines = [
        f"{card['id']} [{card['category']}]",
        f"  English: {card['en']}",
        f"  Spanish: {card['es']}",
        f"  Note: {card['note']}",
    ]
    return "\n".join(lines)


def handle_cli(args: argparse.Namespace) -> int:
    action = getattr(args, "action", "list") or "list"
    value = getattr(args, "value", "") or ""
    lang = getattr(args, "lang", "en") or "en"
    as_json = bool(getattr(args, "json", False))
    try:
        if action == "categories":
            data = list(CATEGORIES)
            if as_json:
                _print_json(data)
            else:
                for name in data:
                    print(name)
            return 0
        if action == "list":
            rows = cards(getattr(args, "category", "") or "", lang)
            if as_json:
                _print_json(rows)
            else:
                for index, card in enumerate(rows):
                    if index:
                        print("")
                    print(f"{card['id']} [{card['category']}] {card['text']}")
                print("")
                print(DISCLAIMER)
            return 0
        if action == "show":
            card = find(value)
            if as_json:
                _print_json(card)
            else:
                print(_format_card(card))
                print(DISCLAIMER)
            return 0
        if action == "search":
            rows = search(value, lang)
            if as_json:
                _print_json(rows)
            else:
                if not rows:
                    print("No saved phrases match that search.")
                for index, card in enumerate(rows):
                    if index:
                        print("")
                    print(f"{card['id']} [{card['category']}] {card['text']}")
            return 0
        if action == "translate":
            result = translate(value, source=lang)
            if as_json:
                _print_json({"query": value, "source": lang, "card": result})
            elif result is None:
                print(
                    "No saved phrase matches that exact text. "
                    "Try search, or use list to read the cards."
                )
            else:
                print(f"{result['source_text']} -> {result['translation']}")
                print(f"({result['id']}) {result['note']}")
            return 0 if result is not None else 1
        if action == "say":
            result = speak(value, lang=lang)
            if as_json:
                _print_json(result)
            else:
                print(result["text"])
                print(f"Local speech: {result['message']}")
            return 0 if result.get("ok") else 1
        if action == "listen":
            result = listen(None, lang=lang)
            if as_json:
                _print_json(result)
            else:
                print(result["message"])
            return 0 if result.get("ok") else 1
        raise TranslatorError("unknown action")
    except TranslatorError as exc:
        if as_json:
            _print_json({"ok": False, "error": str(exc)})
        else:
            print(f"Translator could not finish: {exc}")
        return 2


__all__ = [
    "CATEGORIES",
    "DISCLAIMER",
    "LANGUAGES",
    "NO_ENGINE_NOTE",
    "PHRASES",
    "TranslatorError",
    "add_arguments",
    "cards",
    "disclaimer",
    "find",
    "handle_cli",
    "listen",
    "search",
    "speak",
    "translate",
]
