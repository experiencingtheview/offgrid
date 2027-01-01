"""Role-play scenario library for the OffGrid language lab.

Scenarios are emergency-first role-play simulations where the learner plays
their own side and chooses the phrase they would say.  Every scenario turn
uses an existing phrase id from :mod:`offgrid.phrasebook`; no new phrases are
invented here.  Registers are ordered emergency -> travel practical -> daily
life -> casual/social.  Emergency scenarios sit right after Life First in the
lab.  Daily life and casual scenarios stay locked until verified Tier 2/3
phrases exist.

Pure stdlib data and helpers: no network, no model and no storage.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

REGISTERS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "emergency",
        "label": "Emergency",
        "label_es": "Emergencia",
        "summary": "Medical, breakdown, fire, weather and authorities.",
        "summary_es": "Médico, averías, incendios, clima y autoridades.",
        "unlock_tier": 1,
    },
    {
        "id": "travel",
        "label": "Travel practical",
        "label_es": "Viaje práctico",
        "summary": "Directions, fuel and repairs, lodging, markets, money and local safety.",
        "summary_es": "Direcciones, combustible y reparaciones, alojamiento, mercados, dinero y seguridad local.",
        "unlock_tier": 1,
    },
    {
        "id": "daily",
        "label": "Daily life",
        "label_es": "Vida diaria",
        "summary": "Introductions, small talk, invitations, thanks and apologies.",
        "summary_es": "Presentaciones, charla casual, invitaciones, agradecimientos y disculpas.",
        "unlock_tier": 2,
    },
    {
        "id": "casual",
        "label": "Casual and social",
        "label_es": "Casual y social",
        "summary": "Friends, humor, customs and etiquette (including what NOT to say), and storytelling.",
        "summary_es": "Amistades, humor, costumbres y etiqueta (incluido lo que NO se debe decir) y contar historias.",
        "unlock_tier": 3,
    },
)

_COSTUME_BY_REGISTER = {
    "emergency": "scout-costume-mechanic.webp",
    "travel": "scout-costume-raincoat.webp",
    "daily": "scout-costume-teacher.webp",
    "casual": "scout-costume-cowboy.webp",
}
_POSE_BY_REGISTER = {
    "emergency": "scout-wrench.webp",
    "travel": "scout-pointing.webp",
    "daily": "scout-teacher.webp",
    "casual": "scout-costume-cowboy.webp",
}

_LOCKED_REASONS = {
    "daily": "Unlocks with Tier 2 verified phrases for introductions, thanks and small talk.",
    "casual": "Unlocks with Tier 3 verified phrases for friends, humor and etiquette.",
}


def _turn(phrase_id: str, npc_en: str, npc_es: str) -> Dict[str, str]:
    return {"phrase_id": phrase_id, "npc_en": npc_en, "npc_es": npc_es}


# All blueprint phrase ids come from offgrid.phrasebook.PHRASES.  Blueprints
# whose phrase ids are all present in a language pack are offered; the rest
# stay locked and are reported honestly as planned.
_BLUEPRINTS: Tuple[Dict[str, Any], ...] = (
    # -- Emergency (available with the shared 12 starter phrases) ----------
    {
        "id": "emergency-medical",
        "register": "emergency",
        "unlock_tier": 1,
        "title_en": "Call for medical help",
        "title_es": "Pide ayuda médica",
        "summary_en": "Someone collapses near you. You speak for them and get medical help.",
        "summary_es": "Alguien se desploma cerca de ti. Hablas por esa persona y consigues ayuda médica.",
        "learner_role_en": "Person asking for urgent medical help",
        "learner_role_es": "Persona que pide ayuda médica urgente",
        "npc_role_en": "Neighbour and paramedic",
        "npc_role_es": "Vecino y paramédico",
        "turns": (
            _turn(
                "help",
                "Someone collapses nearby. Call out for help.",
                "Alguien se desploma cerca. Pide ayuda a gritos.",
            ),
            _turn(
                "call-ambulance",
                "The person does not wake up. Tell a bystander to call an ambulance.",
                "La persona no despierta. Pide a alguien que llame a una ambulancia.",
            ),
            _turn(
                "i-need-help",
                "A neighbour arrives. Tell them you need help.",
                "Llega un vecino. Dile que necesitas ayuda.",
            ),
            _turn(
                "hospital",
                "They ask where to take the person. Ask where the hospital is.",
                "Preguntan adónde llevar a la persona. Pregunta dónde está el hospital.",
            ),
        ),
    },
    {
        "id": "emergency-danger",
        "register": "emergency",
        "unlock_tier": 1,
        "title_en": "Warn others about danger",
        "title_es": "Avisa del peligro",
        "summary_en": "An unsafe area or hazard appears. Warn people and call for help.",
        "summary_es": "Aparece una zona peligrosa. Avisa a la gente y pide ayuda.",
        "learner_role_en": "Person warning others at a dangerous site",
        "learner_role_es": "Persona que avisa del peligro en un lugar",
        "npc_role_en": "Bystander walking toward the hazard",
        "npc_role_es": "Persona que camina hacia el peligro",
        "turns": (
            _turn(
                "careful",
                "Someone steps toward a broken wire or unstable area. Warn them.",
                "Alguien camina hacia un cable roto o una zona inestable. Avísale.",
            ),
            _turn(
                "do-not-enter",
                "More people arrive at the doorway. Tell them not to enter.",
                "Llegan más personas a la puerta. Diles que no entren.",
            ),
            _turn(
                "i-need-help",
                "You need another person to keep people back. Ask for help.",
                "Necesitas que otra persona mantenga a la gente atrás. Pide ayuda.",
            ),
            _turn(
                "help",
                "The hazard spreads. Call out for help.",
                "El peligro se extiende. Pide ayuda a gritos.",
            ),
        ),
    },
    {
        "id": "emergency-medicine",
        "register": "emergency",
        "unlock_tier": 1,
        "title_en": "Ask for medicine",
        "title_es": "Pide medicina",
        "summary_en": "You run out of medicine and need a doctor or hospital.",
        "summary_es": "Se te acaba la medicina y necesitas un médico o un hospital.",
        "learner_role_en": "Person who needs medicine now",
        "learner_role_es": "Persona que necesita medicina ahora",
        "npc_role_en": "Neighbour and clinic worker",
        "npc_role_es": "Vecino y personal de la clínica",
        "turns": (
            _turn(
                "medicine",
                "Your medicine is gone. Tell the neighbour what you need.",
                "Ya no tienes medicina. Dile al vecino lo que necesitas.",
            ),
            _turn(
                "doctor",
                "The neighbour asks what kind of help you need. Ask for a doctor.",
                "El vecino pregunta qué ayuda necesitas. Pide un médico.",
            ),
            _turn(
                "hospital",
                "The clinic is closed. Ask where the hospital is.",
                "La clínica está cerrada. Pregunta dónde está el hospital.",
            ),
            _turn(
                "call-ambulance",
                "You feel worse. Ask them to call an ambulance.",
                "Te sientes peor. Pídeles que llamen a una ambulancia.",
            ),
        ),
    },
    # -- Emergency (only with the full phrasebook set) ---------------------
    {
        "id": "emergency-fire",
        "register": "emergency",
        "unlock_tier": 1,
        "title_en": "Fire emergency",
        "title_es": "Emergencia de incendio",
        "summary_en": "Smoke enters the building. Warn people and call the fire department.",
        "summary_es": "Entra humo al edificio. Avisa a la gente y llama a los bomberos.",
        "learner_role_en": "Person raising the alarm in a fire",
        "learner_role_es": "Persona que da la alarma en un incendio",
        "npc_role_en": "Neighbour and fire dispatcher",
        "npc_role_es": "Vecino y operador de bomberos",
        "turns": (
            _turn(
                "fire",
                "Smoke comes from the kitchen. Shout that there is a fire.",
                "Sale humo de la cocina. Grita que hay un incendio.",
            ),
            _turn(
                "call-fire",
                "The neighbour has a phone. Tell them to call the fire department.",
                "El vecino tiene teléfono. Diles que llamen a los bomberos.",
            ),
            _turn(
                "building-unsafe",
                "People try to go back inside. Tell them the building is not safe.",
                "La gente intenta volver a entrar. Diles que el edificio no es seguro.",
            ),
            _turn(
                "careful",
                "A beam falls near the doorway. Warn everyone.",
                "Cae una viga cerca de la puerta. Avisa a todos.",
            ),
        ),
    },
    {
        "id": "emergency-accident",
        "register": "emergency",
        "unlock_tier": 1,
        "title_en": "Road accident",
        "title_es": "Accidente en la carretera",
        "summary_en": "You find a road accident. Call the police and keep the hurt person calm.",
        "summary_es": "Encuentras un accidente. Llama a la policía y calma a la persona herida.",
        "learner_role_en": "Person helping after a road accident",
        "learner_role_es": "Persona que ayuda en un accidente de camino",
        "npc_role_en": "Hurt driver and police dispatcher",
        "npc_role_es": "Conductor herido y operador de policía",
        "turns": (
            _turn(
                "accident",
                "Two vehicles have hit each other. Tell a passer-by there is an accident.",
                "Dos vehículos chocaron. Dile a alguien que hay un accidente.",
            ),
            _turn(
                "call-police",
                "Traffic blocks the road. Ask someone to call the police.",
                "El tráfico bloquea el camino. Pide a alguien que llame a la policía.",
            ),
            _turn(
                "stay-with-me",
                "The driver is frightened. Ask them to stay with you.",
                "El conductor está asustado. Pídele que se quede contigo.",
            ),
            _turn(
                "i-need-help",
                "You cannot move the driver alone. Tell a passer-by you need help.",
                "No puedes mover al conductor solo. Dile a alguien que necesitas ayuda.",
            ),
        ),
    },
    # -- Travel practical (shared 12 starter phrases) ----------------------
    {
        "id": "travel-lost",
        "register": "travel",
        "unlock_tier": 1,
        "title_en": "Lost on the road",
        "title_es": "Perdido en el camino",
        "summary_en": "You are lost and need directions and drinking water.",
        "summary_es": "Estás perdido y necesitas indicaciones y agua potable.",
        "learner_role_en": "Traveller who is lost",
        "learner_role_es": "Viajero que está perdido",
        "npc_role_en": "Local shopkeeper",
        "npc_role_es": "Tendero local",
        "turns": (
            _turn(
                "lost",
                "You arrive in a new town and cannot find your road. Tell the shopkeeper.",
                "Llegas a un pueblo nuevo y no encuentras tu camino. Dilo al tendero.",
            ),
            _turn(
                "speak-english",
                "The shopkeeper speaks fast. Ask if they speak English.",
                "El tendero habla rápido. Pregunta si habla inglés.",
            ),
            _turn(
                "i-need-help",
                "They still look unsure. Tell them you need help.",
                "Aún parecen dudosos. Diles que necesitas ayuda.",
            ),
            _turn(
                "water",
                "Before you go, you need drinking water. Ask where to get it.",
                "Antes de irte, necesitas agua potable. Pregunta dónde conseguirla.",
            ),
        ),
    },
    {
        "id": "travel-water-food",
        "register": "travel",
        "unlock_tier": 1,
        "title_en": "Find water and food",
        "title_es": "Encuentra agua y comida",
        "summary_en": "You reach a market with no supplies. Ask for water and food.",
        "summary_es": "Llegas a un mercado sin provisiones. Pide agua y comida.",
        "learner_role_en": "Traveller buying supplies",
        "learner_role_es": "Viajero que compra provisiones",
        "npc_role_en": "Market seller",
        "npc_role_es": "Vendedor del mercado",
        "turns": (
            _turn(
                "water",
                "First you need drinking water. Ask the seller.",
                "Primero necesitas agua potable. Pregunta al vendedor.",
            ),
            _turn(
                "food",
                "You also need food for the road. Ask for food.",
                "También necesitas comida para el camino. Pide comida.",
            ),
            _turn(
                "speak-english",
                "The seller names foods you do not know. Ask if they speak English.",
                "El vendedor dice comidas que no conoces. Pregunta si habla inglés.",
            ),
            _turn(
                "i-need-help",
                "You still do not understand the price. Tell them you need help.",
                "Aún no entiendes el precio. Diles que necesitas ayuda.",
            ),
        ),
    },
    {
        "id": "travel-medical",
        "register": "travel",
        "unlock_tier": 1,
        "title_en": "Find medical help on a trip",
        "title_es": "Busca ayuda médica de viaje",
        "summary_en": "You need medicine while travelling and ask for a doctor or hospital.",
        "summary_es": "Necesitas medicina de viaje y preguntas por un médico u hospital.",
        "learner_role_en": "Traveller who needs medicine",
        "learner_role_es": "Viajero que necesita medicina",
        "npc_role_en": "Hotel desk worker",
        "npc_role_es": "Recepcionista del alojamiento",
        "turns": (
            _turn(
                "doctor",
                "Your medicine is missing. Ask the desk worker for a doctor.",
                "No tienes tu medicina. Pide un médico al recepcionista.",
            ),
            _turn(
                "hospital",
                "The clinic is far away. Ask where the hospital is.",
                "La clínica está lejos. Pregunta dónde está el hospital.",
            ),
            _turn(
                "medicine",
                "You need a refill. Tell them you need medicine.",
                "Necesitas reponerla. Diles que necesitas medicina.",
            ),
            _turn(
                "speak-english",
                "They speak quickly about the address. Ask if they speak English.",
                "Hablan rápido sobre la dirección. Pregunta si hablan inglés.",
            ),
        ),
    },
    # -- Travel practical (full phrasebook set) ----------------------------
    {
        "id": "travel-shelter",
        "register": "travel",
        "unlock_tier": 1,
        "title_en": "Find shelter for the night",
        "title_es": "Busca refugio para la noche",
        "summary_en": "Night comes and it is cold. Ask for shelter and a safe place to sleep.",
        "summary_es": "Llega la noche y hace frío. Pide refugio y un lugar seguro para dormir.",
        "learner_role_en": "Traveller needing a place to sleep",
        "learner_role_es": "Viajero que necesita dónde dormir",
        "npc_role_en": "Local resident",
        "npc_role_es": "Residente local",
        "turns": (
            _turn(
                "shelter",
                "Night falls and you have no roof. Tell the resident you need shelter.",
                "Cae la noche y no tienes techo. Dile al residente que necesitas refugio.",
            ),
            _turn(
                "cold",
                "The wind is icy. Tell them it is too cold.",
                "El viento es helado. Diles que hace demasiado frío.",
            ),
            _turn(
                "sleep",
                "They offer help. Ask where you can sleep tonight.",
                "Ofrecen ayuda. Pregunta dónde pueden dormir esta noche.",
            ),
            _turn(
                "safe-place",
                "You are unsure about the spot. Ask if this place is safe.",
                "No estás seguro del lugar. Pregunta si este lugar es seguro.",
            ),
        ),
    },
    {
        "id": "travel-directions",
        "register": "travel",
        "unlock_tier": 1,
        "title_en": "Ask for clear directions",
        "title_es": "Pide indicaciones claras",
        "summary_en": "You are lost at a crossroads near a town. Ask for the map and the road north.",
        "summary_es": "Estás perdido en un cruce cerca de un pueblo. Pide el mapa y el camino al norte.",
        "learner_role_en": "Traveller asking for directions",
        "learner_role_es": "Viajero que pide indicaciones",
        "npc_role_en": "Local driver",
        "npc_role_es": "Conductor local",
        "turns": (
            _turn(
                "lost",
                "You stop at a crossroads. Tell the local driver you are lost.",
                "Te detienes en un cruce. Dile al conductor que estás perdido.",
            ),
            _turn(
                "nearest-town",
                "You need supplies and a phone signal. Ask where the nearest town is.",
                "Necesitas provisiones y señal. Pregunta dónde está el pueblo más cercano.",
            ),
            _turn(
                "show-map",
                "The driver gives fast spoken directions. Ask them to show you on the map.",
                "El conductor da indicaciones rápidas. Pídele que te muestre en el mapa.",
            ),
            _turn(
                "road-north",
                "You want to keep heading north. Ask which road goes north.",
                "Quieres seguir al norte. Pregunta qué camino va al norte.",
            ),
        ),
    },
    {
        "id": "travel-water-safety",
        "register": "travel",
        "unlock_tier": 1,
        "title_en": "Check water and food safety",
        "title_es": "Comprueba la seguridad del agua y la comida",
        "summary_en": "You find water and food on the road, but you are not sure they are safe.",
        "summary_es": "Encuentras agua y comida en el camino, pero no sabes si son seguras.",
        "learner_role_en": "Traveller checking water and food",
        "learner_role_es": "Viajero que comprueba agua y comida",
        "npc_role_en": "Local resident and market cook",
        "npc_role_es": "Residente local y cocinero del mercado",
        "turns": (
            _turn(
                "water",
                "You find a water source. Ask where you can get drinking water.",
                "Encuentras una fuente de agua. Pregunta dónde conseguir agua potable.",
            ),
            _turn(
                "unsafe-water",
                "The water looks cloudy. Tell the resident this water is not safe to drink.",
                "El agua se ve turbia. Dile al residente que esta agua no es segura para beber.",
            ),
            _turn(
                "cannot-eat",
                "The cook offers a dish you cannot eat. Tell them you cannot eat this food.",
                "El cocinero ofrece un plato que no puedes comer. Dile que no puedes comer esta comida.",
            ),
            _turn(
                "safe-place",
                "You want to rest nearby. Ask if this place is safe.",
                "Quieres descansar cerca. Pregunta si este lugar es seguro.",
            ),
        ),
    },
    # -- Daily life (locked until Tier 2 verified phrases exist) -----------
    {
        "id": "daily-introductions",
        "register": "daily",
        "unlock_tier": 2,
        "title_en": "Introduce yourself",
        "title_es": "Preséntate",
        "summary_en": "Meet a neighbour: say hello, give your name and say it is nice to meet them.",
        "summary_es": "Conoce a un vecino: saluda, di tu nombre y que es un gusto conocerte.",
        "learner_role_en": "New neighbour",
        "learner_role_es": "Vecino nuevo",
        "npc_role_en": "Long-time neighbour",
        "npc_role_es": "Vecino de siempre",
        "required_phrase_ids": ("hello", "my-name-is", "nice-to-meet-you"),
        "planned_turns": 4,
    },
    {
        "id": "daily-thanks",
        "register": "daily",
        "unlock_tier": 2,
        "title_en": "Thanks, please and apologies",
        "title_es": "Gracias, por favor y disculpas",
        "summary_en": "Ask for something politely, thank someone and say sorry.",
        "summary_es": "Pide algo con cortesía, da las gracias y pide disculpas.",
        "learner_role_en": "Guest",
        "learner_role_es": "Invitado",
        "npc_role_en": "Host",
        "npc_role_es": "Anfitrión",
        "required_phrase_ids": ("please", "thank-you", "sorry", "goodbye"),
        "planned_turns": 4,
    },
    {
        "id": "daily-invitation",
        "register": "daily",
        "unlock_tier": 2,
        "title_en": "Make a simple invitation",
        "title_es": "Haz una invitación sencilla",
        "summary_en": "Invite a neighbour to eat and make small talk about the day.",
        "summary_es": "Invita a un vecino a comer y charla un poco sobre el día.",
        "learner_role_en": "Neighbour making an invitation",
        "learner_role_es": "Vecino que hace una invitación",
        "npc_role_en": "Neighbour",
        "npc_role_es": "Vecino",
        "required_phrase_ids": ("would-you-like", "come-in", "how-are-you", "thank-you"),
        "planned_turns": 4,
    },
    # -- Casual and social (locked until Tier 3 verified phrases exist) ----
    {
        "id": "casual-friends",
        "register": "casual",
        "unlock_tier": 3,
        "title_en": "Friends and storytelling",
        "title_es": "Amistades y contar historias",
        "summary_en": "Greet an old friend, share a joke and tell a short story about the day.",
        "summary_es": "Saluda a un viejo amigo, comparte un chiste y cuenta una historia corta del día.",
        "learner_role_en": "Friend telling a story",
        "learner_role_es": "Amigo que cuenta una historia",
        "npc_role_en": "Old friend",
        "npc_role_es": "Viejo amigo",
        "required_phrase_ids": ("how-are-you", "long-time-no-see", "tell-a-story"),
        "planned_turns": 4,
    },
    {
        "id": "casual-etiquette",
        "register": "casual",
        "unlock_tier": 3,
        "title_en": "Customs and what not to say",
        "title_es": "Costumbres y lo que no se debe decir",
        "summary_en": "Practice polite customs and learn what not to say in a new place.",
        "summary_es": "Practica costumbres corteses y aprende qué no decir en un lugar nuevo.",
        "learner_role_en": "Traveller learning local customs",
        "learner_role_es": "Viajero que aprende costumbres locales",
        "npc_role_en": "Local friend",
        "npc_role_es": "Amigo local",
        "required_phrase_ids": ("excuse-me", "please", "thank-you", "what-not-to-say"),
        "planned_turns": 4,
    },
)


def _clean_ids(rows: Sequence[Mapping[str, Any]]) -> List[str]:
    out: List[str] = []
    for row in rows or ():
        if not isinstance(row, Mapping):
            continue
        ident = str(row.get("id") or row.get("phrase_id") or "").strip()
        if ident and ident not in out:
            out.append(ident)
    return out


def _clean_rows(rows: Sequence[Mapping[str, Any]]) -> Dict[str, Mapping[str, Any]]:
    found: Dict[str, Mapping[str, Any]] = {}
    for row in rows or ():
        if not isinstance(row, Mapping):
            continue
        ident = str(row.get("id") or row.get("phrase_id") or "").strip()
        if ident and ident not in found:
            found[ident] = row
    return found


def _text(row: Mapping[str, Any], key: str) -> str:
    value = row.get(key)
    if isinstance(value, str):
        return value.strip()
    return ""


def _required_ids(blueprint: Mapping[str, Any]) -> Tuple[str, ...]:
    raw = blueprint.get("turns") if blueprint.get("turns") is not None else blueprint.get("required_phrase_ids")
    if raw is None:
        return ()
    if isinstance(raw, (list, tuple)) and raw and isinstance(raw[0], Mapping):
        return tuple(str(turn.get("phrase_id") or "") for turn in raw if isinstance(turn, Mapping))
    if isinstance(raw, (list, tuple)):
        return tuple(str(item) for item in raw if isinstance(item, str))
    return ()


def _pick(blueprint: Mapping[str, Any], base: str, key: str) -> str:
    if str(base or "en").strip().lower() == "es":
        return str(blueprint.get(key + "_es") or blueprint.get(key + "_en") or "")
    return str(blueprint.get(key + "_en") or "")


def _scenario_payload(
    blueprint: Mapping[str, Any],
    by_id: Mapping[str, Mapping[str, Any]],
    base: str,
) -> Dict[str, Any]:
    register = str(blueprint.get("register") or "")
    base_code = str(base or "en").strip().lower() or "en"
    # Scenario scripts exist in English and Spanish only.  Other base
    # languages use the English script and say so honestly instead of
    # labelling English text with the wrong language code.
    script_language = "es" if base_code == "es" else "en"
    script_fallback = script_language != base_code
    turns: List[Dict[str, Any]] = []
    for turn in blueprint.get("turns") or ():
        phrase_id = str(turn.get("phrase_id") or "")
        row = by_id.get(phrase_id) or {}
        base_text = _text(row, "base_text") or _text(row, "en")
        turns.append(
            {
                "npc": _pick(turn, script_language, "npc"),
                "phrase_id": phrase_id,
                "target": _text(row, "target") or _text(row, "target_text"),
                "say": _text(row, "say"),
                "base_text": base_text,
                "npc_language": script_language,
                "npc_fallback": script_fallback,
            }
        )
    return {
        "id": str(blueprint.get("id") or ""),
        "register": register,
        "unlock_tier": int(blueprint.get("unlock_tier") or 1),
        "title": _pick(blueprint, script_language, "title"),
        "title_es": str(blueprint.get("title_es") or ""),
        "summary": _pick(blueprint, script_language, "summary"),
        "summary_es": str(blueprint.get("summary_es") or ""),
        "learner_role": _pick(blueprint, script_language, "learner_role"),
        "npc_role": _pick(blueprint, script_language, "npc_role"),
        "script_language": script_language,
        "script_fallback": script_fallback,
        "turn_count": len(turns),
        "scout_costume": _COSTUME_BY_REGISTER.get(register, "scout-costume-teacher.webp"),
        "scout_pose": str(
            blueprint.get("scout_pose") or _POSE_BY_REGISTER.get(register, "scout-teacher.webp")
        ),
        "phrase_ids": [turn["phrase_id"] for turn in turns],
        "turns": turns,
    }


def build_scenarios(
    rows: Sequence[Mapping[str, Any]],
    code: str,
    base: str = "en",
) -> Dict[str, Any]:
    """Return available role-play scenarios and locked registers for a pack."""
    available_ids = set(_clean_ids(rows))
    by_id = _clean_rows(rows)
    base_code = str(base or "en").strip().lower() or "en"
    registers: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {item["id"]: 0 for item in REGISTERS}
    planned_counts: Dict[str, int] = {item["id"]: 0 for item in REGISTERS}
    planned_total = 0
    total = 0
    for spec in REGISTERS:
        register_id = spec["id"]
        available: List[Dict[str, Any]] = []
        locked: List[Dict[str, Any]] = []
        for blueprint in _BLUEPRINTS:
            if blueprint.get("register") != register_id:
                continue
            required = _required_ids(blueprint)
            if required and all(ident in available_ids for ident in required) and blueprint.get("turns"):
                available.append(_scenario_payload(blueprint, by_id, base_code))
            else:
                missing = [ident for ident in required if ident not in available_ids]
                reason = _LOCKED_REASONS.get(
                    register_id,
                    "Needs verified phrases that are not in this pack yet.",
                )
                if missing and int(spec.get("unlock_tier") or 1) == 1:
                    reason = (
                        "Needs these verified Tier 1 phrases in this pack: "
                        + ", ".join(missing)
                        + "."
                    )
                locked.append(
                    {
                        "id": str(blueprint.get("id") or ""),
                        "title": _pick(blueprint, base_code, "title"),
                        "unlock_tier": int(blueprint.get("unlock_tier") or spec.get("unlock_tier") or 1),
                        "reason": reason,
                        "missing_phrase_ids": missing,
                    }
                )
        count = len(available)
        planned = len(locked)
        unlocked = bool(count)
        locked_reason = ""
        if not unlocked:
            if register_id in _LOCKED_REASONS:
                locked_reason = _LOCKED_REASONS[register_id]
            elif planned:
                locked_reason = locked[0]["reason"]
            else:
                locked_reason = "No scenario content is available yet."
        registers.append(
            {
                "id": register_id,
                "label": str(spec["label"]),
                "label_es": str(spec["label_es"]),
                "summary": str(spec["summary"]),
                "summary_es": str(spec["summary_es"]),
                "unlock_tier": int(spec["unlock_tier"]),
                "available": unlocked,
                "locked_reason": locked_reason,
                "count": count,
                "planned": planned,
                "scenarios": available,
                "locked": locked,
            }
        )
        counts[register_id] = count
        planned_counts[register_id] = planned
        total += count
        planned_total += planned
    return {
        "language": str(code or "").strip().lower(),
        "base_language": base_code,
        "registers": registers,
        "counts": counts,
        "total": total,
        "planned_counts": planned_counts,
        "planned_total": planned_total,
    }


def scenario_by_id(
    rows: Sequence[Mapping[str, Any]],
    scenario_id: Any,
    code: str = "",
    base: str = "en",
) -> Optional[Dict[str, Any]]:
    """Return one available scenario payload, or None when locked/unknown."""
    wanted = str(scenario_id or "").strip()
    if not wanted:
        return None
    built = build_scenarios(rows, code, base)
    for register in built["registers"]:
        for scenario in register["scenarios"]:
            if scenario["id"] == wanted:
                return scenario
    return None


def scenario_report(
    rows: Sequence[Mapping[str, Any]],
    code: str = "",
) -> Dict[str, Any]:
    """Return compact scenario counts by register for coverage reports."""
    built = build_scenarios(rows, code, "en")
    return {
        "counts": dict(built["counts"]),
        "total": int(built["total"]),
        "planned": dict(built["planned_counts"]),
        "planned_total": int(built["planned_total"]),
    }


__all__ = [
    "REGISTERS",
    "build_scenarios",
    "scenario_by_id",
    "scenario_report",
]
