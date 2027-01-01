/* OffGrid setup: offline interface text for the setup wizard.
 *
 * English is the base interface. Spanish setup text is human-written data.
 * Other chosen languages fall back to English until their interface text is
 * translated; the document lang/dir still follows the chosen language.
 * No model, network, account, telemetry or browser storage is used.
 */
(() => {
  "use strict";

  const ES = {
    "local AI, no cloud": "IA local, sin nube",
    "private by default": "privado por defecto",
    "ONE-TIME SETUP": "CONFIGURACIÓN ÚNICA",
    "Let’s get your AI running.": "Pongamos en marcha su IA.",
    "Choose a small starter model to download, connect a model server you already run, or open OffGrid now and add a model later. There is no account and no API key.":
      "Elija un modelo inicial pequeño para descargar, conecte un servidor de modelos que ya usa o abra OffGrid ahora y añada un modelo después. No hay cuenta ni clave de API.",
    "STEP ONE": "PASO UNO",
    "Step one: choose your language": "Paso uno: elija su idioma",
    "Choose the language OffGrid uses for setup, Scout and your default base language in the Language lab. It also sets which language packs are offered.":
      "Elija el idioma que OffGrid usa para la configuración, Scout y su idioma base predeterminado en el laboratorio de idiomas. También define qué paquetes de idiomas se ofrecen.",
    "Your language": "Su idioma",
    "English is the base interface. Spanish setup text is available now; other choices fall back to English until their interface text is translated.":
      "El inglés es la interfaz base. El texto de configuración en español ya está disponible; otras opciones usan inglés hasta que su texto de interfaz esté traducido.",
    "Saving language…": "Guardando idioma…",
    "Language saved. You can change it later.": "Idioma guardado. Puede cambiarlo más tarde.",
    "The language could not be saved.": "No se pudo guardar el idioma.",
    "Checking this computer…": "Comprobando esta computadora…",
    "Looking for an AI that is already installed.": "Buscando una IA que ya esté instalada.",
    "Download progress": "Progreso de la descarga",
    "Default: Qwen2.5-Coder 0.5B, about 0.4 GB.":
      "Predeterminado: Qwen2.5-Coder 0.5B, unos 0.4 GB.",
    "Starter model choice": "Elección de modelo inicial",
    "Language packs (optional)": "Paquetes de idiomas (opcional)",
    "Choose the languages you want to learn. Each pack is a small file and stays on this computer. You can add or remove packs later.":
      "Elija los idiomas que quiere aprender. Cada paquete es un archivo pequeño y se queda en esta computadora. Puede añadir o quitar paquetes más tarde.",
    "Language pack choice": "Elección de paquetes de idiomas",
    "Set up OffGrid · about 0.4 GB": "Configurar OffGrid · unos 0.4 GB",
    "Open OffGrid": "Abrir OffGrid",
    "Try again": "Intentar de nuevo",
    "Skip model for now": "Omitir el modelo por ahora",
    "The tiny starter is about 0.4 GB; the 3B option is about 2 GB. Setup checks free space before downloading and never sends your files to a cloud service. You can close this page later; OffGrid stays on this computer.":
      "El modelo inicial pequeño ocupa unos 0.4 GB; la opción 3B ocupa unos 2 GB. La configuración comprueba el espacio libre antes de descargar y nunca envía sus archivos a un servicio en la nube. Puede cerrar esta página más tarde; OffGrid se queda en esta computadora.",
    "No model yet? Choose “Skip model for now” to prepare Studio without a download, then click “Open OffGrid”. Chat waits until you connect a model server or download a model later on this page.":
      "¿Aún no tiene modelo? Elija «Omitir el modelo por ahora» para preparar Studio sin una descarga y luego pulse «Abrir OffGrid». El chat espera hasta que conecte un servidor de modelos o descargue un modelo más tarde en esta página.",
    "Setup diagnostics": "Diagnósticos de configuración",
    "These checks run on this computer before setup downloads anything. You can copy the report below without including any model data or proxy credentials.":
      "Estas comprobaciones se ejecutan en esta computadora antes de que la configuración descargue algo. Puede copiar el informe de abajo sin incluir datos de modelos ni credenciales de proxy.",
    "Copy diagnostics": "Copiar diagnósticos",
    "Check again": "Comprobar de nuevo",
    "I already have Ollama, LM Studio, or llama.cpp":
      "Ya tengo Ollama, LM Studio o llama.cpp",
    "Start it first, then enter its address or ask OffGrid to look again. OffGrid only connects to a server on this computer and will not use a cloud service.":
      "Inícielo primero, luego escriba su dirección o pida a OffGrid que vuelva a buscar. OffGrid solo se conecta a un servidor en esta computadora y no usará un servicio en la nube.",
    "Server address (include /v1)": "Dirección del servidor (incluya /v1)",
    "Use this server": "Usar este servidor",
    "Ollama: 127.0.0.1:11434/v1. LM Studio: 127.0.0.1:1234/v1.":
      "Ollama: 127.0.0.1:11434/v1. LM Studio: 127.0.0.1:1234/v1.",
    "Your work folder:": "Su carpeta de trabajo:",
    "your home folder": "su carpeta de inicio",
    "No account": "Sin cuenta",
    "No telemetry": "Sin telemetría",
    "Your files stay here": "Sus archivos se quedan aquí",
    "OffGrid setup home": "Inicio de configuración de OffGrid",
    "OffGrid can open without a model": "OffGrid puede abrirse sin un modelo",
    "This computer needs attention": "Esta computadora necesita atención",
    "Choose your starter model": "Elija su modelo inicial",
    "Getting things ready…": "Preparando las cosas…",
    "Downloading the AI engine…": "Descargando el motor de IA…",
    "Downloading the AI model…": "Descargando el modelo de IA…",
    "Starting the AI…": "Iniciando la IA…",
    "OffGrid is ready": "OffGrid está listo",
    "Setup needs attention": "La configuración necesita atención",
    "Working on it…": "Trabajando en ello…",
    "Passed": "Correcto",
    "Warning": "Aviso",
    "Problem": "Problema",
    "Not applicable": "No aplica",
    "Checked": "Comprobado",
    "Check": "Comprobación",
    "Fix:": "Corregir:",
    "Choose one model to download:": "Elija un modelo para descargar:",
    "Download starter model": "Descargar modelo inicial",
    "Download": "Descargar",
    "Starting setup…": "Iniciando configuración…",
    "This can take a minute.": "Esto puede tardar un minuto.",
    "Opening OffGrid…": "Abriendo OffGrid…",
    "Setup is not responding": "La configuración no responde",
    "Close this page and run OffGrid again. The local setup service may have stopped.":
      "Cierre esta página y vuelva a ejecutar OffGrid. El servicio de configuración local puede haberse detenido.",
    "Please try again.": "Inténtelo de nuevo.",
    "Saving language packs…": "Guardando paquetes de idiomas…",
    "Spanish is included.": "El español está incluido.",
    "Spanish is always included.": "El español siempre está incluido.",
    "Language saved.": "Idioma guardado.",
    "No language packs are offered for this base language right now.":
      "No se ofrecen paquetes de idiomas para este idioma base en este momento.",
    "No language packs are available.": "No hay paquetes de idiomas disponibles.",
    "Tier 1 · survival phrases": "Nivel 1 · frases de supervivencia",
    "Tier 2 · vocabulary and sentence building": "Nivel 2 · vocabulario y formación de oraciones",
    "Tier 3 · grammar and conversation practice": "Nivel 3 · gramática y práctica de conversación",
    "Tier 4 · fluency practice": "Nivel 4 · práctica de fluidez",
    "No tier available yet": "Ningún nivel disponible aún",
    "not available yet": "aún no disponible",
    "and": "y",
    "The diagnostics report is not ready yet.": "El informe de diagnósticos aún no está listo.",
    "Diagnostics copied.": "Diagnósticos copiados.",
    "Press Ctrl+C or Command+C to copy the selected report.":
      "Pulse Ctrl+C o Command+C para copiar el informe seleccionado.",
    "Enter the address of your local model server, such as 127.0.0.1:11434/v1.":
      "Escriba la dirección de su servidor de modelos local, por ejemplo 127.0.0.1:11434/v1.",
    "OffGrid setup": "Configuración de OffGrid",
    "Install language": "Idioma de instalación",
    "Base language": "Idioma base",
    "Learn": "Aprender",
    "Included": "Incluido",
    "Installed": "Instalado",
    "Not installed": "No instalado"
  };

  const ATTRS = ["placeholder", "aria-label", "title"];
  const SKIP_TAGS = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "CODE", "PRE", "TEXTAREA"]);
  const normalize = (value) => String(value == null ? "" : value).replace(/\s+/g, " ").trim();
  const textOriginals = new WeakMap();
  const textApplied = new WeakMap();
  const attrOriginals = new WeakMap();
  let current = "en";
  let titleOriginal = "";

  const lookup = (value) => {
    if (current !== "es") return null;
    const key = normalize(value);
    if (Object.prototype.hasOwnProperty.call(ES, key)) return ES[key];
    if (key.startsWith("Download ") && key !== "Download starter model") {
      return "Descargar " + key.slice("Download ".length);
    }
    const tierMatch = key.match(/^(.*) · ((?:Tier \d)(?: and Tier \d)*) not available yet$/);
    if (tierMatch) {
      const available = tierMatch[1]
        .split(" + ")
        .map((part) => (Object.prototype.hasOwnProperty.call(ES, part) ? ES[part] : part))
        .join(" + ");
      const planned = tierMatch[2].replace(/Tier/g, "Nivel");
      return available + " · " + planned + " " + ES["not available yet"];
    }
    return null;
  };

  const t = (value) => {
    const translated = lookup(value);
    return translated !== null ? translated : String(value == null ? "" : value);
  };

  const setTextNode = (node) => {
    const raw = String(node.nodeValue == null ? "" : node.nodeValue);
    const norm = normalize(raw);
    if (!norm) return;
    const last = textApplied.get(node);
    if (!textOriginals.has(node) || (last !== undefined && raw !== last && raw !== textOriginals.get(node))) {
      textOriginals.set(node, raw);
    }
    const source = textOriginals.get(node);
    const hit = lookup(source);
    let next = source;
    if (hit !== null) {
      const match = raw.match(/^(\s*)([\s\S]*?)(\s*)$/);
      next = match ? match[1] + hit + match[3] : hit;
    }
    if (next !== raw) node.nodeValue = next;
    textApplied.set(node, next);
  };

  const setAttrValue = (element, name) => {
    if (!element.hasAttribute(name)) return;
    const raw = element.getAttribute(name);
    const norm = normalize(raw);
    if (!norm) return;
    let saved = attrOriginals.get(element);
    if (!saved) {
      saved = {};
      attrOriginals.set(element, saved);
    }
    if (!Object.prototype.hasOwnProperty.call(saved, name)) saved[name] = raw;
    const source = saved[name];
    const hit = lookup(source);
    const next = hit !== null ? hit : source;
    if (element.getAttribute(name) !== next) element.setAttribute(name, next);
  };

  const apply = (root, language) => {
    if (typeof root === "string" && language === undefined) {
      language = root;
      root = document.body;
    }
    if (language !== undefined && language !== null) {
      current = String(language || "en").trim().toLowerCase() || "en";
    }
    const base = root || document.body;
    if (document.documentElement) {
      document.documentElement.lang = current;
      document.documentElement.dir = current === "ar" || current === "ur" ? "rtl" : "ltr";
    }
    if (!base) return;
    if (base.nodeType === 3) {
      setTextNode(base);
      return;
    }
    if (base.nodeType !== 1 && base.nodeType !== 9 && base.nodeType !== 11) return;
    if (base.nodeType === 1 && SKIP_TAGS.has(String(base.tagName || "").toUpperCase())) return;
    if (base.nodeType !== 9) {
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
        setTextNode(node);
        node = walker.nextNode();
      }
    }
    const elements = base.querySelectorAll ? [base, ...base.querySelectorAll("*")] : [];
    for (const element of elements) {
      if (!element || element.nodeType !== 1 || SKIP_TAGS.has(String(element.tagName || "").toUpperCase())) continue;
      for (const name of ATTRS) setAttrValue(element, name);
    }
    if (base === document.body && document.title) {
      if (!titleOriginal) titleOriginal = document.title;
      const hit = lookup(titleOriginal);
      document.title = hit !== null ? hit : titleOriginal;
    }
  };

  window.OffGridSetupI18n = {
    lang: () => current,
    t,
    apply,
    strings: ES,
  };

  const boot = () => {
    if (document.body) apply(document.body, current);
  };
  if (document.readyState === "loading" && !document.body) {
    document.addEventListener("DOMContentLoaded", boot, { once: true });
  } else {
    boot();
  }
})();
