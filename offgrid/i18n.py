"""Offline interface text localization, with Spanish first.

Human-written Spanish text for the phone Field page, the emergency phrasebook
and the Studio translation tools.  English stays the default and the fallback.
Text is plain data: no model, no network, no account and no telemetry.

Scope for this round:
- the complete Phone Field page user interface (all labels and messages),
- all four Field emergency cards and the five base Field checklists (the
  four later safety checklists stay in English),
- the emergency phrasebook categories and labels,
- sign-in, loading, Phone Home and AR Field static text (browser catalog),
- Studio core shell, translation panel and voice panel text (browser catalog),
- Command Center core navigation and main panel labels (browser catalog).

Remaining gaps: long Command Center help text and deep field-tool panels,
model replies, live server messages, Learning Center lessons, Library documents,
CLI setup text and logs may stay in English.  They are listed in
`coverage_report()` and docs/TRANSLATION.md; OffGrid reports partial coverage,
not full software localization yet.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Mapping

DEFAULT_LOCALE = "en"
SUPPORTED_LOCALES = ("en", "es")
REVIEWED_AT = "2026-12-30"

LOCALE_NAMES: Dict[str, Dict[str, str]] = {
    "en": {"name": "English", "native_name": "English"},
    "es": {"name": "Spanish", "native_name": "Español"},
}


def normalize_locale(value: Any, default: str = DEFAULT_LOCALE) -> str:
    """Map a language tag to a supported locale, or return *default*."""
    text = str(value or "").strip().lower().replace("_", "-")
    if not text:
        return default
    if text in ("es", "spa", "spanish", "espanol", "español"):
        return "es"
    if text.startswith("es-"):
        return "es"
    if text in ("en", "eng", "english"):
        return "en"
    if text.startswith("en-"):
        return "en"
    return default


def locale_names() -> List[Dict[str, str]]:
    return [
        {"code": code, **LOCALE_NAMES[code], "default": code == DEFAULT_LOCALE}
        for code in SUPPORTED_LOCALES
    ]


# ---------------------------------------------------------------------------
# Phone Field page user interface strings
# ---------------------------------------------------------------------------

FIELD_UI_EN: Dict[str, str] = {
    "title": "OffGrid Field",
    "connection": "Local emergency help",
    "connection_update": "Update ready",
    "connection_offline": "Offline",
    "connection_offline_copy": "Offline copy",
    "connection_old_offline_copy": "Old offline copy",
    "offline_copy_loaded": "Offline copy loaded. Last saved {when}.",
    "offline_old_copy_loaded": "Old offline copy loaded. Last saved {when}.",
    "offline_earlier_session": "an earlier session",
    "offline_hub_reported": "The local hub reported: {reason}.",
    "offline_may_be_out_of_date": "This copy may be out of date.",
    "offline_connect_refresh": "Connect to the local hub, then refresh, for the latest guidance.",
    "connection_unpaired": "Not paired",
    "back": "Back to OffGrid Home",
    "nav_ar": "AR",
    "install": "Install",
    "refresh": "Refresh",
    "install_title": "Keep this on your Home Screen",
    "install_copy": "Install needs HTTPS or localhost. On an open LAN HTTP link, use Add to Home Screen instead.",
    "install_copy_secure": "Install needs HTTPS or localhost. On this secure page, use Install or your browser's Add to Home Screen.",
    "install_copy_http": "Install needs HTTPS or localhost. On an open LAN HTTP link, use your browser's Share or menu to Add to Home Screen. The page still works over your local network.",
    "install_copy_help": "Install needs HTTPS or localhost. On an open LAN HTTP link, use Add to Home Screen: iPhone/iPad Share → Add to Home Screen; Android browser menu → Add to Home screen. No account is needed.",
    "update_title": "New Field version ready",
    "update_copy": "A newer Offline Field version is available. Refresh to update.",
    "update_copy_version": "A newer Field version ({version}) is ready. Refresh to update.",
    "update_copy_cache": "The offline Field cache has a newer version ({version}). Refresh to update.",
    "update_copy_ready": "A newer Offline Field version is now ready. Refresh to update.",
    "update_refresh": "Refresh to update",
    "toolbar_label": "Reading options",
    "large_text": "Large text",
    "test_pairing": "Test pairing",
    "test_loading": "Testing the phone pairing…",
    "test_passed": "Pairing test passed. This phone can load the Field guidance.",
    "test_failed": "Pairing test failed. Check Wi-Fi and try again.",
    "language": "Language",
    "disclaimer": "General guidance only, not medical or professional advice.",
    "list_label": "Emergency cards and checklists",
    "group_cards": "Emergency cards",
    "group_checklists": "Field checklists",
    "group_phrasebook": "Emergency phrasebook",
    "empty": "No field cards were returned. Refresh when the local connection is back.",
    "kind_card": "Emergency card",
    "kind_checklist": "Field checklist",
    "kind_phrase": "Phrasebook",
    "default_heading": "OffGrid field guidance",
    "read_aloud": "Read aloud",
    "stop": "Stop",
    "speech_ready": "Read aloud uses this browser's built-in voice.",
    "speech_missing": "This browser has no built-in speech. The full text is shown above.",
    "speech_reading": "Reading with the browser voice. OffGrid sends no text to a cloud service; your browser may use its own voice engine.",
    "speech_finished": "Finished reading.",
    "speech_failed": "The browser voice could not read this text. Read it above.",
    "speech_start_failed": "The browser voice could not start. Read the text above.",
    "speech_empty": "There is no text to read.",
    "audio_stopped": "Audio stopped.",
    "pairing_failed_not_paired": "Pairing test failed: this phone is not paired.",
    "pairing_error_not_paired": "This phone is not paired. On your computer, show the Field pairing code and scan it again. If you only have the Studio phone code, open the Field page from OffGrid Home after pairing.",
    "pairing_failed_load": "Pairing test failed: /phone/api/field did not load.",
    "pairing_failed_hub": "Pairing test failed: the local phone hub did not answer.",
    "load_error": "Field guidance could not load.",
    "hub_error": "The local OffGrid phone hub did not answer. Check Wi-Fi and try Refresh.",
    "loading": "Loading field cards…",
    "loaded_note": "Field guidance stays on this local network.",
    "pairing_passed_count": "Pairing test passed: /phone/api/field loaded {cards} cards and {checklists} checklists.",
    "updated": "Updated {time}",
    "privacy": "Served by OffGrid on your own network. Cards work as text without speech. No account, cloud service or telemetry.",
    "phrase_english": "English",
    "phrase_spanish": "Español",
    "phrase_say": "Say it (rough guide)",
    "phrase_speak": "Read Spanish aloud",
    "phrase_note": "Phrasebook is a communication aid, not medical or legal advice. Use your local emergency number.",
    "phrase_category": "Category",
    "phrase_all": "All categories",
    "phrase_search": "Search phrases",
    "phrase_search_placeholder": "English or Spanish",
}

FIELD_UI_ES: Dict[str, str] = {
    "title": "OffGrid Field",
    "connection": "Ayuda de emergencia local",
    "connection_update": "Actualización lista",
    "connection_offline": "Sin conexión",
    "connection_offline_copy": "Copia sin conexión",
    "connection_old_offline_copy": "Copia sin conexión antigua",
    "offline_copy_loaded": "Copia sin conexión cargada. Guardada por última vez: {when}.",
    "offline_old_copy_loaded": "Copia sin conexión antigua cargada. Guardada por última vez: {when}.",
    "offline_earlier_session": "una sesión anterior",
    "offline_hub_reported": "El centro local informó: {reason}.",
    "offline_may_be_out_of_date": "Esta copia puede estar desactualizada.",
    "offline_connect_refresh": "Conéctese al centro local y actualice para obtener la guía más reciente.",
    "connection_unpaired": "Sin emparejar",
    "back": "Volver a OffGrid Inicio",
    "nav_ar": "RA",
    "install": "Instalar",
    "refresh": "Actualizar",
    "install_title": "Conserve esto en su pantalla de inicio",
    "install_copy": "La instalación necesita HTTPS o localhost. En un enlace HTTP de red local, use Agregar a la pantalla de inicio.",
    "install_copy_secure": "La instalación necesita HTTPS o localhost. En esta página segura, use Instalar o Agregar a la pantalla de inicio del navegador.",
    "install_copy_http": "La instalación necesita HTTPS o localhost. En un enlace HTTP de red local, use Compartir o el menú del navegador para Agregar a la pantalla de inicio. La página sigue funcionando en su red local.",
    "install_copy_help": "La instalación necesita HTTPS o localhost. En un enlace HTTP de red local, use Agregar a la pantalla de inicio: en iPhone/iPad, Compartir → Agregar a la pantalla de inicio; en Android, menú del navegador → Agregar a la pantalla de inicio. No se necesita cuenta.",
    "update_title": "Nueva versión de Campo lista",
    "update_copy": "Hay una versión más nueva de Campo sin conexión. Actualice para usarla.",
    "update_copy_version": "La versión más nueva de Campo ({version}) está lista. Actualice para usarla.",
    "update_copy_cache": "La caché de Campo sin conexión tiene una versión más nueva ({version}). Actualice para usarla.",
    "update_copy_ready": "La versión más nueva de Campo sin conexión está lista. Actualice para usarla.",
    "update_refresh": "Actualizar ahora",
    "toolbar_label": "Opciones de lectura",
    "large_text": "Texto grande",
    "test_pairing": "Probar emparejamiento",
    "test_loading": "Probando el emparejamiento del teléfono…",
    "test_passed": "Emparejamiento correcto. Este teléfono puede cargar la guía de Campo.",
    "test_failed": "Falló la prueba de emparejamiento. Revise el Wi-Fi e inténtelo de nuevo.",
    "language": "Idioma",
    "disclaimer": "Solo orientación general; no es consejo médico ni profesional.",
    "list_label": "Tarjetas de emergencia y listas de campo",
    "group_cards": "Tarjetas de emergencia",
    "group_checklists": "Listas de campo",
    "group_phrasebook": "Frases de emergencia",
    "empty": "No se recibieron tarjetas de campo. Actualice cuando vuelva la conexión local.",
    "kind_card": "Tarjeta de emergencia",
    "kind_checklist": "Lista de campo",
    "kind_phrase": "Frase de emergencia",
    "default_heading": "Guía de campo de OffGrid",
    "read_aloud": "Leer en voz alta",
    "stop": "Detener",
    "speech_ready": "Leer en voz alta usa la voz integrada de este navegador.",
    "speech_missing": "Este navegador no tiene voz integrada. El texto completo está arriba.",
    "speech_reading": "Leyendo con la voz del navegador. OffGrid no envía texto a un servicio en la nube; su navegador puede usar su propio motor de voz.",
    "speech_finished": "Lectura terminada.",
    "speech_failed": "La voz del navegador no pudo leer este texto. Léalo arriba.",
    "speech_start_failed": "La voz del navegador no pudo iniciar. Lea el texto arriba.",
    "speech_empty": "No hay texto para leer.",
    "audio_stopped": "Audio detenido.",
    "pairing_failed_not_paired": "Falló la prueba de emparejamiento: este teléfono no está emparejado.",
    "pairing_error_not_paired": "Este teléfono no está emparejado. En su computadora, muestre el código de emparejamiento de Campo y escanéelo otra vez. Si solo tiene el código de Studio, abra la página de Campo desde OffGrid Inicio después de emparejar.",
    "pairing_failed_load": "Falló la prueba de emparejamiento: /phone/api/field no cargó.",
    "pairing_failed_hub": "Falló la prueba de emparejamiento: el centro local del teléfono no respondió.",
    "load_error": "No se pudo cargar la guía de campo.",
    "hub_error": "El centro local de OffGrid no respondió. Revise el Wi-Fi y pulse Actualizar.",
    "loading": "Cargando tarjetas de campo…",
    "loaded_note": "La guía de campo permanece en esta red local.",
    "pairing_passed_count": "Emparejamiento correcto: /phone/api/field cargó {cards} tarjetas y {checklists} listas.",
    "updated": "Actualizado {time}",
    "privacy": "Servido por OffGrid en su propia red. Las tarjetas funcionan como texto sin voz. Sin cuenta, servicio en la nube ni telemetría.",
    "phrase_english": "Inglés",
    "phrase_spanish": "Español",
    "phrase_say": "Dígalo (guía aproximada)",
    "phrase_speak": "Leer en español",
    "phrase_note": "El libro de frases es una ayuda para comunicarse, no es consejo médico ni legal. Use el número de emergencia local.",
    "phrase_category": "Categoría",
    "phrase_all": "Todas las categorías",
    "phrase_search": "Buscar frases",
    "phrase_search_placeholder": "Inglés o español",
}

FIELD_UI: Dict[str, Dict[str, str]] = {"en": FIELD_UI_EN, "es": FIELD_UI_ES}


def ui_strings(locale: str = DEFAULT_LOCALE) -> Dict[str, str]:
    """Return the Field page strings for *locale*, with English fallback."""
    code = normalize_locale(locale)
    merged = dict(FIELD_UI_EN)
    merged.update(FIELD_UI.get(code, {}))
    return merged


def t(key: str, locale: str = DEFAULT_LOCALE, **values: Any) -> str:
    """Return one localized string; unknown keys return the key itself."""
    text = ui_strings(locale).get(str(key), str(key))
    if values:
        try:
            return text.format(**values)
        except (KeyError, IndexError, ValueError):
            return text
    return text


# ---------------------------------------------------------------------------
# Spanish emergency cards and checklists (matching field_mode.py ids)
# ---------------------------------------------------------------------------

FIELD_DISCLAIMER_ES = (
    "Esto es solo orientación general, no consejo médico ni profesional. "
    "No sustituye la capacitación, el manual oficial ni los servicios de "
    "emergencia locales."
)

SPANISH_CARDS: Dict[str, Dict[str, Any]] = {
    "first_aid": {
        "title": "Primeros auxilios",
        "intro": "Orientación general para los primeros minutos. Manténgase a salvo y llame a ayuda pronto.",
        "call_first": (
            "Llame primero a los servicios de emergencia locales si hay sangrado "
            "intenso, dificultad para respirar, dolor en el pecho, una lesión grave "
            "en la cabeza o envenenamiento. Si no está seguro, llame. Siga las "
            "instrucciones del operador."
        ),
        "steps": [
            "Compruebe que la escena es segura para usted. No se convierta en una segunda víctima.",
            "Llame a los servicios de emergencia locales. Ponga el teléfono en altavoz y siga sus instrucciones.",
            "Compruebe si la persona responde y respira con normalidad.",
            "Si no responde y no respira con normalidad, empiece compresiones en el pecho según su entrenamiento. Presione fuerte y rápido en el centro del pecho. Deje que el operador lo guíe.",
            "Si hay sangrado intenso, presione fuerte la herida con un paño limpio o un vendaje. Siga presionando hasta que llegue la ayuda.",
            "Si se atraganta, dé golpes en la espalda y compresiones abdominales si está entrenado. Deténgase si la persona respira o pierde el conocimiento.",
            "Mantenga a la persona abrigada y quieta. No le dé comida ni bebida si está somnolienta o gravemente herida.",
            "Deténgase y busque ayuda experta si no está seguro o si la persona empeora.",
        ],
        "do_not": [
            "No mueva a una persona con sospecha de lesión en el cuello o la espalda, salvo que esté en peligro inmediato.",
            "No toque sangre, vómito o fluidos corporales sin guantes ni barrera.",
            "No dé medicamentos salvo que un médico o un servicio de toxicología se lo indique.",
        ],
    },
    "water": {
        "title": "Agua",
        "intro": "Pasos seguros para beber agua cuando no está seguro de que esté limpia.",
        "call_first": "Esto es orientación general, no una prueba de laboratorio ni una garantía de seguridad. Siga las indicaciones de salud pública locales.",
        "steps": [
            "Use la fuente más segura que tenga. El agua embotellada sellada es lo mejor.",
            "Si el agua se ve turbia, déjela reposar. Cuele el agua clara con un paño limpio.",
            "Haga hervir el agua clara a borbotones durante al menos 1 minuto. Déjela enfriar antes de beber. Hierva más tiempo en gran altitud o según indique el personal de salud local.",
            "Si no puede hervir, use un filtro de agua hecho para gérmenes. Siga sus instrucciones exactamente. La mayoría de los filtros no eliminan químicos ni virus.",
            "Si el personal de salud local indica usar un desinfectante, siga la etiqueta. No mezcle químicos.",
            "Guarde el agua tratada en un recipiente limpio y tapado. Etiquételo para que las personas sepan que está tratada.",
            "Use agua tratada para beber, cocinar, cepillarse los dientes y lavar alimentos.",
        ],
        "do_not": [
            "No beba agua superficial sin tratar, agua de inundación ni agua con combustible o con color u olor químico.",
            "No mezcle cloro ni otros químicos, y no use limpiadores con perfume o aditivos para el agua.",
            "No confíe en que el agua se vea clara u huela bien como prueba de que es segura.",
        ],
    },
    "fire": {
        "title": "Fuego",
        "intro": "Proteja primero a las personas. Salga si el fuego no es pequeño y fácil de controlar.",
        "call_first": "Llame primero a los servicios de emergencia locales si un fuego no se apaga, crece o el humo llena una habitación. Si debe salir, salga ahora.",
        "steps": [
            "Saque primero a todos. Manténgase agachado bajo el humo si debe moverse.",
            "Cierre las puertas al salir. Vaya a su punto de encuentro y cuente a las personas.",
            "Solo intente apagar un fuego pequeño si está a salvo y tiene el extintor correcto. Quite el pasador, apunte a la base, presione y barra.",
            "Para un fuego pequeño de aceite en una sartén, apague el calor si es seguro. Cubra la sartén con una tapa de metal o una manta ignífuga. No mueva la sartén.",
            "Si hay un fuego de generador, batería, solar o eléctrico, aléjese y llame a ayuda. No use agua.",
            "Deténgase si el fuego crece, el humo se extiende o no tiene una salida segura. Salga y llame a ayuda.",
            "No vuelva a entrar hasta que el personal de emergencia diga que es seguro.",
        ],
        "do_not": [
            "No use agua en fuegos eléctricos, de aceite o de grasa.",
            "No abra una puerta caliente. Tóquela primero con el dorso de la mano. Si está caliente, use otra salida.",
            "No vuelva a entrar por mascotas ni por cosas.",
        ],
    },
    "power": {
        "title": "Electricidad",
        "intro": "Seguridad con electricidad, generadores y baterías. Trate la electricidad como letal.",
        "call_first": "Llame primero a los servicios de emergencia locales si hay una descarga, humo, fuego o una persona herida. No toque a una persona que pueda seguir en contacto con la electricidad.",
        "steps": [
            "Desenchufe el cable o corte la electricidad en un punto seguro antes de tocar un dispositivo. No abra un panel eléctrico.",
            "Mantenga la zona seca. Use zapatos con suelas secas y no se pare en agua.",
            "Mantenga los generadores afuera, lejos de puertas, ventanas y rejillas de ventilación. El monóxido de carbono puede matar.",
            "Nunca conecte un generador al cableado de la casa sin un interruptor de transferencia adecuado o un enclavamiento aprobado. La alimentación inversa puede matar a trabajadores de servicios públicos.",
            "No reinicie un disyuntor más de una vez. Si vuelve a saltar, déjelo apagado y busque la falla.",
            "Si una batería se hincha, se calienta, huele mal o humea, aléjese y llame a emergencias. No la toque con las manos desnudas.",
            "Deténgase si ve chispas, humo, marcas de quemadura u olor a quemado. Salga de la zona y llame a ayuda.",
        ],
        "do_not": [
            "No trabaje en cableado de red eléctrica energizado ni abra un panel de servicio. Use un electricista calificado.",
            "No use agua en un fuego eléctrico energizado.",
            "No use cables dañados, enchufes agrietados ni un generador en interiores.",
        ],
    },
}

SPANISH_CHECKLISTS: Dict[str, Dict[str, Any]] = {
    "before_work": {
        "title": "Antes del trabajo de campo",
        "summary": "Una revisión breve antes del trabajo al aire libre o de reparación.",
        "steps": [
            "Dígale a alguien adónde va y cuándo volverá.",
            "Revise el clima, la luz del día y su ruta de salida.",
            "Lleve agua, comida, una linterna, un botiquín de primeros auxilios y una forma de pedir ayuda.",
            "Use guantes, protección para los ojos y zapatos seguros para la tarea.",
            "Tenga un extintor o agua y un plan para cualquier llama.",
        ],
        "stop_conditions": [
            "No empiece si una tormenta, inundación, fuego o estructura insegura bloquea su ruta.",
            "Deténgase y pida ayuda si alguien está herido o en peligro.",
        ],
    },
    "water": {
        "title": "Prepare el agua segura",
        "summary": "Revise el agua limpia antes de beber o cocinar.",
        "steps": [
            "Elija la fuente más limpia. El agua embotellada sellada es la más segura.",
            "Deje reposar el agua turbia. Cuélela con un paño limpio.",
            "Hierva el agua clara al menos 1 minuto. Déjela enfriar antes de beber.",
            "Si no puede hervir, use un filtro hecho para gérmenes y siga sus instrucciones.",
            "Guarde el agua tratada en un recipiente limpio y tapado. Etiquételo.",
        ],
        "stop_conditions": [
            "No beba agua con combustible, color o olor químico.",
            "Deténgase si no puede hervir ni tratar el agua. Pida ayuda al personal de salud local.",
        ],
    },
    "fire": {
        "title": "Use el fuego con seguridad",
        "summary": "Revise la zona antes de encender cualquier llama.",
        "steps": [
            "Revise las reglas y prohibiciones locales de fuego antes de encender algo.",
            "Limpie pasto seco, papel, combustible y salientes lejos del área del fuego.",
            "Tenga agua, arena o el extintor correcto cerca.",
            "Vigile a los niños, las mascotas y el viento.",
            "Apague el fuego por completo antes de irse.",
        ],
        "stop_conditions": [
            "Deténgase si sube el viento, se extiende el humo o el fuego crece fuera del círculo.",
            "Nunca use agua en un fuego eléctrico o de aceite. Salga y llame a emergencias.",
        ],
    },
    "first_aid": {
        "title": "Prepare primeros auxilios",
        "summary": "Prepárese antes de que alguien resulte herido.",
        "steps": [
            "Guarde los números de emergencia locales y su ubicación en papel.",
            "Revise el botiquín de primeros auxilios y reponga lo que falte.",
            "Póngase guantes antes de ayudar con sangre.",
            "Revise primero la escena para no convertirse en una segunda víctima.",
            "Llame a emergencias por lesiones graves, dificultad para respirar o sangrado intenso.",
        ],
        "stop_conditions": [
            "Deténgase y llame a emergencias si la persona no respira, sangra mucho o está menos alerta.",
            "Siga las indicaciones del operador y del personal médico. Esto no es un diagnóstico médico.",
        ],
    },
    "power": {
        "title": "Revisión de electricidad y generador",
        "summary": "Revise la seguridad de electricidad y baterías antes de usarlas.",
        "steps": [
            "Mantenga los generadores afuera, lejos de puertas, ventanas y rejillas.",
            "Use un interruptor de transferencia adecuado o un enclavamiento aprobado para el cableado de la casa.",
            "Revise cables, enchufes y carcasas de baterías por daños antes de usarlos.",
            "Mantenga seca el área de trabajo. Apague y desconecte la fuente antes de tocar una pieza.",
            "Instale una alarma de monóxido de carbono que funcione donde duermen las personas.",
        ],
        "stop_conditions": [
            "Deténgase si ve chispas, humo, marcas de quemadura, baterías hinchadas u olor a quemado.",
            "No trabaje en cableado de red eléctrica energizado. Llame a un electricista calificado.",
            "Nunca conecte un generador al cableado de la casa sin un interruptor de transferencia.",
        ],
    },
}


def field_card_plain_text_es(card_id: str) -> str:
    card = SPANISH_CARDS.get(str(card_id or ""))
    if card is None:
        return ""
    lines = [card["title"].upper(), "=" * len(card["title"]), ""]
    lines.append(card["intro"])
    lines.append("")
    lines.append("LLAME PRIMERO: " + card["call_first"])
    lines.append("")
    lines.append("Pasos:")
    for number, step in enumerate(card["steps"], 1):
        lines.append(f"{number}. {step}")
    lines.append("")
    lines.append("No haga:")
    for item in card["do_not"]:
        lines.append("- " + item)
    lines.append("")
    lines.append(FIELD_DISCLAIMER_ES)
    return "\n".join(lines).strip() + "\n"


def field_checklist_plain_text_es(checklist_id: str) -> str:
    item = SPANISH_CHECKLISTS.get(str(checklist_id or ""))
    if item is None:
        return ""
    lines = [item["title"].upper(), "=" * len(item["title"]), "", item["summary"], ""]
    lines.append("Comprobaciones:")
    for number, step in enumerate(item["steps"], 1):
        lines.append(f"{number}. {step}")
    lines.append("")
    lines.append("Condiciones para detenerse:")
    for note in item["stop_conditions"]:
        lines.append("- " + note)
    lines.append("")
    lines.append(FIELD_DISCLAIMER_ES)
    return "\n".join(lines).strip() + "\n"


def localize_field_snapshot(snapshot: Mapping[str, Any], locale: str = DEFAULT_LOCALE) -> Dict[str, Any]:
    """Return a Field snapshot with Spanish card and checklist text when asked.

    English input is returned unchanged (a copy).  Missing Spanish entries fall
    back to the English text instead of showing a blank card.
    """
    out = copy.deepcopy(dict(snapshot))
    code = normalize_locale(locale)
    out["locale"] = code
    if code != "es":
        return out
    out["disclaimer"] = FIELD_DISCLAIMER_ES
    cards: List[Dict[str, Any]] = []
    for card in out.get("cards") or []:
        if not isinstance(card, dict):
            continue
        item = dict(card)
        card_id = str(item.get("id") or "")
        spanish = SPANISH_CARDS.get(card_id)
        if spanish is not None:
            item["title"] = spanish["title"]
            item["intro"] = spanish["intro"]
            item["text"] = field_card_plain_text_es(card_id)
        cards.append(item)
    out["cards"] = cards
    checklists: List[Dict[str, Any]] = []
    for checklist in out.get("checklists") or []:
        if not isinstance(checklist, dict):
            continue
        item = dict(checklist)
        checklist_id = str(item.get("id") or "")
        spanish = SPANISH_CHECKLISTS.get(checklist_id)
        if spanish is not None:
            item["title"] = spanish["title"]
            item["summary"] = spanish["summary"]
            item["text"] = field_checklist_plain_text_es(checklist_id)
        checklists.append(item)
    out["checklists"] = checklists
    return out


def coverage_report() -> Dict[str, Any]:
    """Describe what this localization round covers and what it does not."""
    return {
        "reviewed_at": REVIEWED_AT,
        "locales": locale_names(),
        "field_ui_keys": {code: len(FIELD_UI.get(code, {})) for code in SUPPORTED_LOCALES},
        "field_cards_es": len(SPANISH_CARDS),
        "field_checklists_es": len(SPANISH_CHECKLISTS),
        "covered": [
            "Phone Field page: all labels, messages and status text",
            "Phone Field emergency cards: all 4 cards in Spanish",
            "Phone Field base checklists: the 5 base checklists in Spanish",
            "Emergency phrasebook: English and Spanish for every phrase",
            "Sign-in and loading pages: static text and error messages",
            "Studio core shell, translation panel and voice panel static text",
            "Phone Home and AR Field static text and common status messages",
            "Command Center core navigation, main panel labels and first-run setup labels",
        ],
        "not_covered": [
            "Phone Field safety checklists added later (cistern disinfection, battery fire and swelling, road and trail stop lines, night power steps, drone repeater flight and Part 107 quick list) stay in English",
            "AR Field diagnostics dialogs and some dynamic component readouts can stay in English",
            "Command Center long help text, deep field-tool panels, dynamic goal tiles and live server messages can stay in English",
            "Studio chat replies, model notes and some live server messages can stay in English",
            "Learning Center lesson content and Library documents are not translated (Language lab interface labels are translated)",
            "CLI output, setup page, logs and diagnostic JSON stay in English",
        ],
        "claim": "partial",
    }


__all__ = [
    "DEFAULT_LOCALE",
    "FIELD_DISCLAIMER_ES",
    "FIELD_UI",
    "FIELD_UI_EN",
    "FIELD_UI_ES",
    "LOCALE_NAMES",
    "REVIEWED_AT",
    "SPANISH_CARDS",
    "SPANISH_CHECKLISTS",
    "SUPPORTED_LOCALES",
    "coverage_report",
    "field_card_plain_text_es",
    "field_checklist_plain_text_es",
    "locale_names",
    "localize_field_snapshot",
    "normalize_locale",
    "t",
    "ui_strings",
]
