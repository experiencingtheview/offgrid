/* OffGrid Home and AR Field: offline English/Spanish static text. */
(() => {
  "use strict";

  const STORAGE_KEY = "offgrid-field-language";
  const ES = {
    "local phone access": "acceso local del teléfono",
    "Field": "Campo",
    "AR field": "AR campo",
    "Refresh": "Actualizar",
    "Keep this close": "Tenga esto a mano",
    "Save OffGrid Home to your phone's Home Screen for one-tap access.":
      "Guarde OffGrid Home en la pantalla de inicio de su teléfono para acceder con un toque.",
    "How to install": "Cómo instalar",
    "Install app": "Instalar aplicación",
    "Home": "Casa",
    "Connecting": "Conectando",
    "Connecting to OffGrid Studio…": "Conectando con OffGrid Studio…",
    "Controls": "Controles",
    "lights, fans & simple switches": "luces, ventiladores y conmutadores simples",
    "Home status": "Estado de la casa",
    "No home connected yet": "Aún no hay una casa conectada",
    "Open OffGrid Studio on your computer, choose Home, and connect Home Assistant. Then refresh this page.":
      "Abra OffGrid Studio en su computadora, elija Casa y conecte Home Assistant. Luego actualice esta página.",
    "Served by OffGrid Studio on your own network. No account, cloud service or telemetry.":
      "Servido por OffGrid Studio en su propia red. Sin cuenta, servicio en la nube ni telemetría.",
    "Open OffGrid Field cards and checklists": "Abrir las tarjetas y listas de OffGrid Field",
    "Open the camera AR field view": "Abrir la vista de campo AR con cámara",
    "Refresh home status": "Actualizar el estado de la casa",
    "Home is connected.": "La casa está conectada.",
    "Control on": "Control activado",
    "Read-only": "Solo lectura",
    "Not paired": "Sin emparejar",
    "This phone is not paired with Studio.": "Este teléfono no está emparejado con Studio.",
    "Open OffGrid Studio on your computer, choose Phone, and scan the new QR code.":
      "Abra OffGrid Studio en su computadora, elija Teléfono y escanee el nuevo código QR.",
    "Install OffGrid Home for one-tap access and a small offline shell.":
      "Instale OffGrid Home para acceder con un toque y tener una pequeña copia sin conexión.",
    "Add OffGrid Home to your Home Screen from your browser's Share or menu. Some browsers only show the full install prompt over HTTPS; the page itself works on your local network.":
      "Añada OffGrid Home a la pantalla de inicio desde Compartir o el menú del navegador. Algunos navegadores solo muestran la instalación completa por HTTPS; la página funciona en su red local.",
    "iPhone/iPad: Share → Add to Home Screen. Android: browser menu → Add to Home screen. The page is served by Studio on your local network and needs no account.":
      "iPhone/iPad: Compartir → Añadir a la pantalla de inicio. Android: menú del navegador → Añadir a la pantalla de inicio. La página la sirve Studio en su red local y no necesita cuenta.",
    "Turn on": "Encender",
    "Turn off": "Apagar",
    "Updated": "Actualizado",
    "On": "Encendido",
    "Off": "Apagado",
    "1 device": "1 dispositivo",
    "devices": "dispositivos",
    "Home status is unavailable.": "El estado de la casa no está disponible.",
    "Unavailable": "No disponible",
    "No reading": "Sin lectura",
    "That control was not accepted.": "Ese control no fue aceptado.",
    "The control could not be sent.": "No se pudo enviar el control.",
    "Not configured": "Sin configurar",
    "Snapshot only": "Solo instantánea",
    "Start camera": "Iniciar cámara",
    "Stop camera": "Detener cámara",
    "Live camera": "Cámara en vivo",
    "No camera": "Sin cámara",
    "Camera blocked": "Cámara bloqueada",
    "Snapshot": "Instantánea",
    "Start camera for a live backdrop, or take a snapshot. OffGrid overlays a read-only inventory of this computer and configured local devices. It does not know where those devices are in the room.":
      "Inicie la cámara para un fondo en vivo o tome una instantánea. OffGrid superpone un inventario de solo lectura de esta computadora y de los dispositivos locales configurados. No sabe dónde están esos dispositivos en la habitación.",
    "Enable live camera": "Activar cámara en vivo",
    "Loading…": "Cargando…",
    "checking": "comprobando",
    "All": "Todo",
    "Take snapshot": "Tomar instantánea",
    "Component diagnostics": "Diagnósticos del componente",
    "Component": "Componente",
    "Refresh readings": "Actualizar lecturas",
    "Back to OffGrid Home": "Volver a OffGrid Home",
    "Augmented reality component view": "Vista de componentes de realidad aumentada",
    "Close diagnostics": "Cerrar diagnósticos",
    "Local components": "Componentes locales",
    "See this system and its local devices": "Vea este sistema y sus dispositivos locales",
    "This system": "Este sistema",
    "Local device": "Dispositivo local",
    "No diagnostics reported.": "No se informaron diagnósticos.",
    "Diagnostic summary": "Resumen de diagnóstico",
    "Parts checked": "Piezas comprobadas",
    "Errors": "Errores",
    "Warnings": "Avisos",
    "Network": "Red",
    "Adapter": "Adaptador",
    "Endpoint": "Punto de conexión",
    "Scope": "Alcance",
    "Configured local address": "Dirección local configurada",
    "Unknown": "Desconocido",
    "Field inventory": "Inventario de campo",
    "All components": "Todos los componentes",
    "No components were discovered yet.": "Aún no se descubrieron componentes.",
    "AR diagnostics are unavailable.": "Los diagnósticos AR no están disponibles.",
    "This phone is not paired. Return Home and scan a fresh code from Studio.":
      "Este teléfono no está emparejado. Vuelva a Casa y escanee un código nuevo de Studio.",
    "Could not reach OffGrid Studio.": "No se pudo conectar con OffGrid Studio.",
    "Live camera needs a secure page. Enable the local HTTPS view once, or use Take snapshot. The component HUD works with either image.":
      "La cámara en vivo necesita una página segura. Active la vista HTTPS local una vez o use Tomar instantánea. El HUD de componentes funciona con cualquiera de las dos imágenes.",
    "Requesting camera permission…": "Solicitando permiso de cámara…",
    "Live field view. Select a highlighted component for diagnostics.":
      "Vista de campo en vivo. Seleccione un componente resaltado para ver sus diagnósticos.",
    "Camera permission was denied.": "Se denegó el permiso de cámara.",
    "No camera was found.": "No se encontró una cámara.",
    "The camera could not start.": "La cámara no pudo iniciar.",
    "Camera snapshot loaded. Select a highlighted component for its full diagnostics.":
      "Instantánea cargada. Seleccione un componente resaltado para ver sus diagnósticos completos.",
    "Preparing the local secure camera view…": "Preparando la vista segura local de cámara…",
    "The secure camera view could not start.": "La vista segura de cámara no pudo iniciar.",
    "Opening local HTTPS. Accept the one-time certificate warning, then allow camera access.":
      "Abriendo HTTPS local. Acepte el aviso de certificado de un solo uso y luego permita el acceso a la cámara.",
    "Served on your local network. No cloud, account or telemetry.":
      "Servido en su red local. Sin nube, cuenta ni telemetría.",
    "Network HUD, not physical geolocation.": "HUD de red, no geolocalización física.",
    "Language": "Idioma"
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
    } catch (error) { /* keep looking */ }
    try {
      const saved = window.localStorage.getItem(STORAGE_KEY);
      if (saved) return String(saved).toLowerCase().startsWith("es") ? "es" : "en";
    } catch (error) { /* storage may be blocked */ }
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
        const nextTitle = lookup(document.title);
        if (nextTitle !== null) document.title = nextTitle;
      }
    } finally {
      applying = false;
    }
  };

  const observers = new WeakMap();
  const observe = (root) => {
    if (!root || typeof MutationObserver !== "function" || observers.has(root) || current !== "es") return;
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
    if (!document.body || document.getElementById("phone-language")) return;
    const host = document.querySelector(".top-actions, .ar-top");
    if (!host) return;
    const select = document.createElement("select");
    select.id = "phone-language";
    select.className = "phone-language-select";
    select.setAttribute("aria-label", t("Language"));
    for (const code of SUPPORTED) {
      const option = document.createElement("option");
      option.value = code;
      option.textContent = code === "es" ? "Español" : "English";
      if (code === current) option.selected = true;
      select.appendChild(option);
    }
    select.addEventListener("change", () => setLang(select.value));
    host.appendChild(select);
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
    } catch (error) { /* reload without cleanup */ }
    window.location.reload();
  };

  const boot = () => {
    if (document.documentElement) document.documentElement.lang = current === "es" ? "es" : "en";
    apply(document.body);
    injectPicker();
    // Watch only interface-only status areas.  Device, control and component
    // data are never observed, so user or device names are never translated.
    for (const selector of ["#status", "#policy", "#updated", "#error", "#install-card", "#empty", "#ar-empty", "#ar-message", "#ar-count", "#ar-health"]) {
      observe(document.querySelector(selector));
    }
  };

  window.PhoneI18n = {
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
