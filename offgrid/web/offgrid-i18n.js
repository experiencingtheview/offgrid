/* OffGrid Studio, sign-in and loading pages: offline English/Spanish UI text.
 *
 * The Spanish text is human-written plain data.  It needs no model, no
 * network, no account and no telemetry.  Only exact interface strings are
 * translated; user text and model output are never changed.
 */
(() => {
  "use strict";

  const STORAGE_KEY = "offgrid-language";
  const ES = {
    // Shared / sign-in / loading.
    "OffGrid Studio · sign in": "OffGrid Studio · iniciar sesión",
    "private Studio": "Studio privado",
    "Access key required": "Se necesita clave de acceso",
    "Sign in to Studio": "Iniciar sesión en Studio",
    "Enter the access key used to start this Studio. It is sent only to the local Studio server and is not put in the address bar.":
      "Escriba la clave de acceso usada para iniciar este Studio. Solo se envía al servidor local de Studio y no se pone en la barra de direcciones.",
    "Access key": "Clave de acceso",
    "Open Studio": "Abrir Studio",
    "or use a pairing code": "o use un código de emparejamiento",
    "Pair this device": "Emparejar este dispositivo",
    "Enter the one-time code shown in Studio on the owner device. The code works once and expires after 10 minutes.":
      "Escriba el código de un solo uso que muestra Studio en el dispositivo del propietario. El código funciona una vez y vence a los 10 minutos.",
    "Pairing code": "Código de emparejamiento",
    "Device name": "Nombre del dispositivo",
    "optional": "opcional",
    "Kitchen tablet": "Tableta de la cocina",
    "This label helps the owner find and revoke this device later.":
      "Esta etiqueta ayuda al propietario a encontrar y revocar este dispositivo más tarde.",
    "Loopback access does not require a key unless one was configured.":
      "El acceso local no requiere clave salvo que se haya configurado una.",
    "Enter the Studio access key.": "Escriba la clave de acceso de Studio.",
    "Checking…": "Comprobando…",
    "That access key was not accepted.": "Esa clave de acceso no fue aceptada.",
    "Enter the pairing code.": "Escriba el código de emparejamiento.",
    "Pairing…": "Emparejando…",
    "That pairing code was not accepted. It may be expired or already used.":
      "Ese código de emparejamiento no fue aceptado. Puede haber vencido o ya estar usado.",
    "Pairing is not available on this Studio.": "El emparejamiento no está disponible en este Studio.",
    "The Studio session could not be started.": "No se pudo iniciar la sesión de Studio.",
    "Studio could not be reached. Check that it is still running.":
      "No se pudo conectar con Studio. Compruebe que sigue funcionando.",
    "Starting the offline coding team…": "Iniciando el equipo de programación sin conexión…",
    "Language": "Idioma",
    "English": "English",
    "Español": "Español",

    // Studio top bar and panels.
    "offline coding team": "equipo de programación sin conexión",
    "starting": "iniciando",
    "Team": "Equipo",
    "Models": "Modelos",
    "Home": "Casa",
    "Mechanic": "Mecánica",
    "Guides": "Guías",
    "Training": "Entrenamiento",
    "Phone": "Teléfono",
    "Log out": "Cerrar sesión",
    "LAN peers": "Pares en la red local",
    "checking": "comprobando",
    "Save your vehicle, generator, appliance or electrical equipment. Get a safe first plan and the official manual lookup. A plan is not a full service manual.":
      "Guarde su vehículo, generador, aparato o equipo eléctrico. Obtenga un primer plan seguro y la búsqueda del manual oficial. Un plan no es un manual de servicio completo.",
    "Train verified knowledge": "Entrenar conocimiento verificado",
    "Equipment": "Equipo",
    "What is wrong?": "¿Qué falla?",
    "example: generator will not start": "ejemplo: el generador no arranca",
    "Build safe plan": "Crear plan seguro",
    "Check official recalls online": "Comprobar retiros oficiales en línea",
    "Optional. You approve the fields first. Recheck reminders are local; results are not saved.":
      "Opcional. Usted aprueba primero los campos. Los avisos de nueva comprobación son locales; los resultados no se guardan.",
    "I agree to this one-time send.": "Acepto este envío único.",
    "Send this check": "Enviar esta comprobación",
    "Cancel": "Cancelar",
    "Name": "Nombre",
    "Kind": "Tipo",
    "Vehicle": "Vehículo",
    "Generator": "Generador",
    "Electrical": "Eléctrico",
    "Appliance": "Aparato",
    "Other equipment": "Otro equipo",
    "Year": "Año",
    "Make": "Marca",
    "Model": "Modelo",
    "VIN": "VIN",
    "Serial": "Número de serie",
    "Official manual link": "Enlace al manual oficial",
    "Notes": "Notas",
    "Add equipment": "Añadir equipo",
    "Use the manufacturer's manual for your exact model. Do not open a fuel system, gas line, service panel, or sealed refrigerant system. Call a qualified technician for that work.":
      "Use el manual del fabricante para su modelo exacto. No abra un sistema de combustible, línea de gas, panel de servicio ni sistema sellado de refrigerante. Llame a un técnico calificado para ese trabajo.",
    "Build guides": "Crear guías",
    "not checked": "sin comprobar",
    "Turn a saved tutorial transcript into a review checklist. It stays on this device, and it is a draft — not a manual.":
      "Convierta una transcripción de tutorial guardada en una lista de comprobación para revisar. Se queda en este dispositivo y es un borrador, no un manual.",
    "Transcript file": "Archivo de transcripción",
    "workspace path, .txt, .srt or .vtt": "ruta del espacio de trabajo, .txt, .srt o .vtt",
    "tutorial.txt": "tutorial.txt",
    "Guide name": "Nombre de la guía",
    "MaxxFan install": "Instalación de MaxxFan",
    "Replace a saved guide with the same name": "Reemplazar una guía guardada con el mismo nombre",
    "Build checklist": "Crear lista de comprobación",
    "Every step is unverified. Check the official manual and ask a qualified person before propane, AC power, battery, generator or roof work.":
      "Cada paso no está verificado. Consulte el manual oficial y pregunte a una persona calificada antes de trabajar con propano, corriente alterna, baterías, generadores o techos.",
    "Model names": "Nombres de modelos",
    "Give each local model a name. The chat model menu uses these names. In the CLI's":
      "Dé un nombre a cada modelo local. El menú de modelos del chat usa estos nombres. En la CLI,",
    ", start a turn with “hey NAME” to switch.": ", empiece un turno con «hey NOMBRE» para cambiar.",
    "Endpoint": "Punto de conexión",
    "Model ID": "ID del modelo",
    "first loaded model": "primer modelo cargado",
    "Ada": "Ada",
    "Add named model": "Añadir modelo con nombre",
    "Reload page to update the chat menu": "Recargar la página para actualizar el menú de chat",
    "What should happen?": "¿Qué debe pasar?",
    "Pick a safe outcome. OffGrid turns it into a Home Assistant automation using the devices you already have; nothing else is controlled.":
      "Elija un resultado seguro. OffGrid lo convierte en una automatización de Home Assistant usando los dispositivos que ya tiene; no se controla nada más.",
    "Connect Home Assistant": "Conectar Home Assistant",
    "needed once": "solo una vez",
    "Undo this connection": "Deshacer esta conexión",
    "Add another home": "Añadir otra casa",
    "Home Assistant address": "Dirección de Home Assistant",
    "Long-lived access token": "Token de acceso de larga duración",
    "In Home Assistant: Profile → Security → Long-lived access tokens → Create token.":
      "En Home Assistant: Perfil → Seguridad → Tokens de acceso de larga duración → Crear token.",
    "Test connection": "Probar conexión",
    "Name this home": "Nombre de esta casa",
    "Allow OffGrid to switch lights, fans and simple switches, and set numbers":
      "Permitir que OffGrid encienda luces, ventiladores y conmutadores simples, y ajuste números",
    "Read-only is the default. OffGrid will not control locks, covers, valves or climate from this guided setup. Preview the exact changes before anything is saved or enabled.":
      "Solo lectura es lo predeterminado. OffGrid no controlará cerraduras, persianas, válvulas ni clima desde esta configuración guiada. Vea los cambios exactos antes de guardar o activar algo.",
    "Preview changes": "Vista previa de los cambios",
    "Back": "Atrás",
    "Preview — nothing saved yet": "Vista previa — aún no se guardó nada",
    "Connect these devices": "Conectar estos dispositivos",
    "Back to selection": "Volver a la selección",
    "Measure this workspace and machine, run the optional tests, and review what training learned.":
      "Mida este espacio de trabajo y esta máquina, ejecute las pruebas opcionales y revise lo que aprendió el entrenamiento.",
    "Software paths": "Rutas de software",
    "comma-separated": "separadas por comas",
    "Interval": "Intervalo",
    "seconds": "segundos",
    "Max files": "Máximo de archivos",
    "Keep reports": "Conservar informes",
    "Test timeout": "Tiempo límite de prueba",
    "Run the test command": "Ejecutar el comando de prueba",
    "Test command": "Comando de prueba",
    "Probe this machine's hardware": "Detectar el hardware de esta máquina",
    "Ask the local model for notes": "Pedir notas al modelo local",
    "Accept measured lessons immediately": "Aceptar lecciones medidas de inmediato",
    "Save setup": "Guardar configuración",
    "Run one cycle": "Ejecutar un ciclo",
    "Use your phone": "Use su teléfono",
    "not running": "no está en marcha",
    "Scan a one-time code with your phone on the same local network. The phone gets home status and only the safe controls enabled in Studio. No account or cloud service.":
      "Escanee un código de un solo uso con su teléfono en la misma red local. El teléfono recibe el estado de la casa y solo los controles seguros activados en Studio. Sin cuenta ni servicio en la nube.",
    "Pairing QR code": "Código QR de emparejamiento",
    "Or open this address on your phone:": "O abra esta dirección en su teléfono:",
    "Show pairing code": "Mostrar código de emparejamiento",
    "Stop phone access": "Detener acceso del teléfono",
    "The QR code works once and expires after 10 minutes. On your phone, use Share or the browser menu → Add to Home Screen. If your firewall asks, allow OffGrid on private networks.":
      "El código QR funciona una vez y vence a los 10 minutos. En su teléfono, use Compartir o el menú del navegador → Añadir a la pantalla de inicio. Si el cortafuegos lo pide, permita OffGrid en redes privadas.",

    // Studio translation panel.
    "Translate": "Traducir",
    "Offline translation: English and Spanish": "Traducción sin conexión: inglés y español",
    "Offline translation": "Traducción sin conexión",
    "Translate English and Spanish on this device. No cloud, no account, no telemetry. Unverified languages show a draft warning. Mesh mode keeps a message within 200 bytes.":
      "Traduzca inglés y español en este dispositivo. Sin nube, sin cuenta, sin telemetría. Los idiomas sin verificar muestran un aviso de borrador. El modo malla mantiene el mensaje en 200 bytes o menos.",
    "From language": "Idioma de origen",
    "To language": "Idioma de destino",
    "Spanish": "Español",
    "Swap": "Invertir",
    "Swap languages": "Invertir idiomas",
    "From": "De",
    "To": "A",
    "default local model": "modelo local predeterminado",
    "Local model name": "Nombre del modelo local",
    "Translation mode": "Modo de traducción",
    "Text": "Texto",
    "Mesh text (short)": "Texto malla (corto)",
    "Mode": "Modo",
    "Checking language verification…": "Comprobando la verificación de idiomas…",
    "Type or paste a short message…": "Escriba o pegue un mensaje corto…",
    "Text to translate": "Texto para traducir",
    "0 characters": "0 caracteres",
    "Clear": "Borrar",
    "Speak translation": "Leer traducción en voz alta",
    "Voice: record": "Voz: grabar",
    "Voice: stop and translate": "Voz: detener y traducir",
    "Stop audio": "Detener audio",
    "Voice-to-voice": "Voz a voz",
    "Voice uses the phone hub. The hub sends audio to the local voice helper on 127.0.0.1:8100. Audio stays on this local network. Voice accuracy is not verified on a phone yet.":
      "La voz usa el concentrador del teléfono. El concentrador envía el audio al ayudante de voz local en 127.0.0.1:8100. El audio se queda en esta red local. La precisión de la voz aún no está verificada en un teléfono.",
    "Translation failed.": "La traducción falló.",
    "Type a message to translate.": "Escriba un mensaje para traducir.",
    "Choose two different languages.": "Elija dos idiomas diferentes.",
    "No phrasebook entries.": "No hay frases en el libro.",
    "Loading phrasebook…": "Cargando libro de frases…",
    "Emergency phrasebook (human-written text, not a model check)":
      "Libro de frases de emergencia (texto escrito a mano, no es una comprobación del modelo)",
    "Voice uses the local phone helper (transcribe, translate, speak). Start it with sh scripts/termux_voice.sh. If the helper is off, browser speech is the fallback. Voice accuracy is not verified until a proof runs.":
      "La voz usa el ayudante local del teléfono (transcribir, traducir, hablar). Inícielo con sh scripts/termux_voice.sh. Si el ayudante está apagado, la voz del navegador es la alternativa. La precisión de la voz no está verificada hasta que se ejecute una prueba.",
    "Use English": "Usar inglés",
    "Speak Spanish": "Leer en español",
    "Phrasebook text is human-written for this offline app. Rough pronunciation guides are not a substitute for a local speaker.":
      "El texto del libro de frases está escrito a mano para esta aplicación sin conexión. Las guías de pronunciación son aproximadas y no sustituyen a un hablante local.",
    "Phrasebook needs the local Studio status.": "El libro de frases necesita el estado local de Studio.",
    "Language verification status is unavailable. Treat translation as an unverified draft.":
      "El estado de verificación de idiomas no está disponible. Trate la traducción como un borrador sin verificar.",
    "No proof is saved for this device.": "No hay una prueba guardada para este dispositivo.",
    "The saved proof is for another device.": "La prueba guardada es de otro dispositivo.",
    "Saved proof is for another device.": "La prueba guardada es de otro dispositivo.",
    "The saved proof did not pass.": "La prueba guardada no pasó.",
    "verified on this device.": "verificado en este dispositivo.",
    "NOT verified on this device. Translation is a draft.":
      "NO verificado en este dispositivo. La traducción es un borrador.",
    "verified on this device (spot-check only)": "verificado en este dispositivo (solo comprobación por muestreo)",
    "NOT verified on this device; this is a draft": "NO verificado en este dispositivo; esto es un borrador",
    "ready": "lista",
    "translating": "traduciendo",
    "recording": "grabando",
    "transcribing": "transcribiendo",
    "done": "hecho",
    "unavailable": "no disponible",
    "There is no translated text to speak.": "No hay texto traducido para leer.",
    "Speech failed. The text is shown above. Start the local voice helper with sh scripts/termux_voice.sh, or read the text.":
      "La lectura falló. El texto se muestra arriba. Inicie el ayudante de voz local con sh scripts/termux_voice.sh o lea el texto.",
    "Local voice helper was not ready, so the browser voice is reading the translation. The browser voice may use its own network service. Start sh scripts/termux_voice.sh for local speech.":
      "El ayudante de voz local no estaba listo, así que la voz del navegador lee la traducción. La voz del navegador puede usar su propio servicio de red. Inicie sh scripts/termux_voice.sh para la voz local.",
    "This browser cannot record audio. Type the text instead.":
      "Este navegador no puede grabar audio. Escriba el texto.",
    "Recording. Speak, then tap Stop and translate. Audio stays on this local network.":
      "Grabando. Hable y luego pulse Detener y traducir. El audio se queda en esta red local.",
    "Transcribed locally. Translating now. Check the text: voice accuracy is not verified until a proof runs.":
      "Transcrito localmente. Traduciendo ahora. Revise el texto: la precisión de la voz no está verificada hasta que se ejecute una prueba.",
    "No audio was recorded. Tap Voice: record and speak, then stop.":
      "No se grabó audio. Pulse Voz: grabar, hable y luego detenga.",
    "this browser cannot resample audio": "este navegador no puede remuestrear audio",
    "the browser could not read the recording": "el navegador no pudo leer la grabación",
    "the local audio could not play": "el audio local no se pudo reproducir",
    "the local helper heard no speech": "el ayudante local no oyó voz",

    // Studio voice panel.
    "Voice": "Voz",
    "Voice chat: say “Hey OffGrid”": "Chat de voz: diga «Hey OffGrid»",
    "Voice chat": "Chat de voz",
    "off": "apagado",
    "Tap": "Toque",
    "Local wake": "Activación local",
    "Start listening": "Empezar a escuchar",
    "Stop": "Detener",
    "Local talk": "Habla local",
    "Speak replies": "Leer respuestas en voz alta",
    "Local talk sends one recorded message to the Termux voice helper on this phone. Start it with":
      "Habla local envía un mensaje grabado al ayudante de voz de Termux en este teléfono. Inícielo con",
    "Local wake hears “Hey OffGrid” on the phone; Chrome speech stays the fallback.":
      "La activación local oye «Hey OffGrid» en el teléfono; la voz de Chrome queda como alternativa.",
    "Local reply speech uses the phone's speech model when the helper is ready. Browser speech stays the fallback.":
      "La voz de respuesta local usa el modelo de voz del teléfono cuando el ayudante está listo. La voz del navegador queda como alternativa.",
    "Local wake needs the small keyword model. After it hears the wake word, speak your message and tap":
      "La activación local necesita el modelo pequeño de palabras clave. Después de oír la palabra de activación, diga su mensaje y pulse",
    "Stop and send": "Detener y enviar",
    "Voice uses this browser's speech service.": "La voz usa el servicio de voz de este navegador.",
    "It may need a network connection. Text chat stays available.":
      "Puede necesitar conexión de red. El chat de texto sigue disponible.",
    "Local talk is on": "Habla local está activado",
    "Voice chat is on": "El chat de voz está activado",
    "Listening…": "Escuchando…",
    "Speaking…": "Hablando…",
    "Listening for your message…": "Escuchando su mensaje…",
    "Heard the wake word…": "Palabra de activación oída…",
    "Wake word heard:": "Palabra de activación oída:",
    "Listening for “Hey OffGrid”": "Escuchando «Hey OffGrid»",
    "Listening locally for “Hey OffGrid”…": "Escuchando localmente «Hey OffGrid»…",
    "Starting…": "Iniciando…",
    "Stop wake": "Detener activación",
    "Local talk only": "Solo habla local",
    "Local talk ready": "Habla local lista",
    "Sending…": "Enviando…",
    "Thinking…": "Pensando…",
    "Recording locally…": "Grabando localmente…",
    "Transcribing locally…": "Transcribiendo localmente…",
    "mic off": "micrófono apagado",
    "I could not find the chat box. Open the chat and try again.":
      "No encontré el cuadro de chat. Abra el chat y vuelva a intentarlo.",
    "I could not send that. Tap the send button, or type it in the chat.":
      "No pude enviar eso. Pulse el botón de enviar o escríbalo en el chat.",
    "The reply is taking a while. Listening again.":
      "La respuesta está tardando. Escuchando de nuevo.",
    "Voice could not start. Check the microphone permission and try again.":
      "La voz no pudo iniciar. Revise el permiso del micrófono y vuelva a intentarlo.",
    "Local wake needs microphone access and the Web Audio API.":
      "La activación local necesita acceso al micrófono y la API Web Audio.",
    "Stop the local recording before you start local wake.":
      "Detenga la grabación local antes de iniciar la activación local.",
    "Local talk recorded no audio. Tap Local talk and speak, then tap Stop and send.":
      "Habla local no grabó audio. Pulse Habla local, hable y luego pulse Detener y enviar.",
    "Local talk needs microphone access and a browser with MediaRecorder.":
      "Habla local necesita acceso al micrófono y un navegador con MediaRecorder.",
    "This browser does not offer speech recognition. Use the text chat, or open Studio in Chrome on Android with a speech service.":
      "Este navegador no ofrece reconocimiento de voz. Use el chat de texto o abra Studio en Chrome en Android con un servicio de voz."
  };

  const SUPPORTED = ["en", "es"];
  const ATTRS = ["placeholder", "aria-label", "title", "alt"];
  const SKIP_TAGS = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "CODE", "PRE", "TEXTAREA"]);

  const normalize = (value) => String(value == null ? "" : value).replace(/\s+/g, " ").trim();

  let current = "en";

  const detect = () => {
    try {
      const params = new URLSearchParams(window.location.search || "");
      const fromUrl = params.get("lang");
      if (fromUrl) {
        const code = String(fromUrl).toLowerCase().startsWith("es") ? "es" : "en";
        try { window.localStorage.setItem(STORAGE_KEY, code); } catch (error) { /* ignore */ }
        return code;
      }
    } catch (error) {
      /* keep looking */
    }
    try {
      const saved = window.localStorage.getItem(STORAGE_KEY);
      if (saved) return String(saved).toLowerCase().startsWith("es") ? "es" : "en";
    } catch (error) {
      /* storage may be blocked */
    }
    try {
      return String(window.navigator.language || "").toLowerCase().startsWith("es") ? "es" : "en";
    } catch (error) {
      return "en";
    }
  };

  current = detect();

  const lookup = (value) => {
    if (current !== "es") return null;
    const key = normalize(value);
    return Object.prototype.hasOwnProperty.call(ES, key) ? ES[key] : null;
  };

  const translateValue = (value) => {
    const text = String(value == null ? "" : value);
    const match = text.match(/^(\s*)([\s\S]*?)(\s*)$/);
    if (!match) return text;
    const translated = lookup(match[2]);
    if (translated === null) return text;
    return match[1] + translated + match[3];
  };

  const t = (value, fallback) => {
    const translated = lookup(value);
    if (translated !== null) return translated;
    return fallback === undefined ? String(value == null ? "" : value) : String(fallback);
  };

  let applying = false;

  const apply = (root) => {
    if (current !== "es") return;
    const base = root || document.body;
    if (!base) return;
    applying = true;
    try {
      if (base.nodeType === 3) {
        const next = translateValue(base.nodeValue);
        if (next !== base.nodeValue) base.nodeValue = next;
        return;
      }
      if (base.nodeType !== 1 && base.nodeType !== 9 && base.nodeType !== 11) return;
      if (base.nodeType === 1 && SKIP_TAGS.has(String(base.tagName || "").toUpperCase())) return;
      const walker = document.createTreeWalker(base, NodeFilter.SHOW_TEXT, {
        acceptNode(node) {
          const parent = node.parentElement;
          if (parent && SKIP_TAGS.has(String(parent.tagName || "").toUpperCase())) {
            return NodeFilter.FILTER_REJECT;
          }
          return normalize(node.nodeValue) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
        }
      });
      let node = walker.nextNode();
      while (node) {
        const next = translateValue(node.nodeValue);
        if (next !== node.nodeValue) node.nodeValue = next;
        node = walker.nextNode();
      }
      const elements = base.querySelectorAll ? [base, ...base.querySelectorAll("*")] : [];
      for (const element of elements) {
        if (element.nodeType !== 1 || SKIP_TAGS.has(String(element.tagName || "").toUpperCase())) continue;
        for (const name of ATTRS) {
          if (!element.hasAttribute(name)) continue;
          const value = element.getAttribute(name);
          const next = lookup(value);
          if (next !== null && next !== value) element.setAttribute(name, next);
        }
      }
      if (base === document.body) {
        const title = document.title;
        const nextTitle = lookup(title);
        if (nextTitle !== null) document.title = nextTitle;
      }
    } finally {
      applying = false;
    }
  };

  const observers = new WeakMap();

  const observe = (root) => {
    if (!root || typeof MutationObserver !== "function" || observers.has(root)) return;
    let observer = null;
    const flush = (records) => {
      if (applying || current !== "es") return;
      for (const record of records) {
        if (record.type === "childList") {
          record.addedNodes.forEach((node) => apply(node));
        } else if (record.type === "characterData") {
          const next = translateValue(record.target.nodeValue);
          if (next !== record.target.nodeValue) {
            applying = true;
            record.target.nodeValue = next;
            applying = false;
          }
        } else if (record.type === "attributes") {
          const element = record.target;
          const value = element.getAttribute(record.attributeName);
          const next = lookup(value);
          if (next !== null && next !== value) {
            applying = true;
            element.setAttribute(record.attributeName, next);
            applying = false;
          }
        }
      }
      if (observer) observer.takeRecords();
    };
    observer = new MutationObserver(flush);
    observer.observe(root, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ATTRS,
    });
    observers.set(root, observer);
  };

  const injectPicker = () => {
    if (!document.body || document.getElementById("offgrid-language-picker")) return;
    const box = document.createElement("div");
    box.id = "offgrid-language-picker";
    box.className = "offgrid-language-picker";
    const label = document.createElement("label");
    const text = document.createElement("span");
    text.className = "offgrid-sr-only";
    text.textContent = t("Language");
    const select = document.createElement("select");
    select.id = "offgrid-language-select";
    select.setAttribute("aria-label", t("Language"));
    for (const code of SUPPORTED) {
      const option = document.createElement("option");
      option.value = code;
      option.textContent = code === "es" ? "Español" : "English";
      if (code === current) option.selected = true;
      select.appendChild(option);
    }
    select.addEventListener("change", () => setLang(select.value));
    label.appendChild(text);
    label.appendChild(select);
    box.appendChild(label);
    document.body.appendChild(box);
  };

  const setLang = (code) => {
    const next = String(code || "").toLowerCase().startsWith("es") ? "es" : "en";
    try { window.localStorage.setItem(STORAGE_KEY, next); } catch (error) { /* ignore */ }
    try {
      const url = new URL(window.location.href);
      if (url.searchParams.has("lang")) {
        url.searchParams.delete("lang");
        window.history.replaceState(null, "", url.pathname + url.search + url.hash);
      }
    } catch (error) {
      /* reload without cleanup */
    }
    window.location.reload();
  };

  const boot = () => {
    if (document.documentElement) document.documentElement.lang = current === "es" ? "es" : "en";
    apply(document.body);
    injectPicker();
    const badge = document.getElementById("offgrid-badge");
    if (badge) observe(badge);
    if (document.body && document.body.id === "offgrid-control") {
      /* Control Center loads its own script; this hook is unused there. */
    }
  };

  window.OffGridI18n = {
    lang: () => current,
    t,
    apply,
    observe,
    setLang,
    strings: ES,
    supported: SUPPORTED.slice(),
  };

  if (document.readyState === "loading" && !document.body) {
    document.addEventListener("DOMContentLoaded", boot, { once: true });
  } else {
    boot();
  }
})();
