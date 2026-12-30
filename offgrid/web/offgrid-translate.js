/* OffGrid Studio: offline translation panel (text, short mesh text, local voice). */
(() => {
  "use strict";

  const badge = document.getElementById("offgrid-badge");
  const actions = badge && badge.querySelector(".offgrid-actions");
  if (!badge || !actions) return;

  const STATUS_URL = "/v1/offgrid/translate";
  const TRANSLATE_URL = "/v1/offgrid/translate";
  const TRANSCRIBE_URL = "/v1/offgrid/translate/transcribe";
  const SPEECH_URL = "/v1/offgrid/translate/speech";
  const MESH_LIMIT = 200;
  const LANGUAGE_NAMES = { en: "English", es: "Spanish" };

  const make = (tag, attrs, children) => {
    const node = document.createElement(tag);
    Object.keys(attrs || {}).forEach((key) => {
      const value = attrs[key];
      if (value === undefined || value === null || value === false) return;
      if (key === "class") node.className = String(value);
      else if (key === "text") node.textContent = String(value);
      else if (key === "hidden") node.hidden = Boolean(value);
      else if (key === "disabled") node.disabled = Boolean(value);
      else if (key === "checked") node.checked = Boolean(value);
      else if (key === "value") node.value = String(value);
      else if (key.startsWith("data-")) node.setAttribute(key, String(value));
      else node.setAttribute(key, String(value));
    });
    (children || []).forEach((child) => {
      if (child === null || child === undefined) return;
      node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    });
    return node;
  };

  const button = make("button", {
    id: "offgrid-translate-toggle",
    type: "button",
    text: "Translate",
    title: "Offline translation: English and Spanish",
    "aria-controls": "offgrid-translate",
    "aria-expanded": "false",
  });
  const logout = document.getElementById("offgrid-logout");
  actions.insertBefore(button, logout || null);

  const statusLine = make("span", { id: "offgrid-translate-status", role: "status", "aria-live": "polite", text: "checking" });
  const head = make("div", { class: "offgrid-translate-head" }, [make("strong", { text: "Offline translation" }), statusLine]);
  const lede = make("p", {
    class: "offgrid-translate-lede",
    text: "Translate English and Spanish on this device. No cloud, no account, no telemetry. Unverified languages show a draft warning. Mesh mode keeps a message within 200 bytes.",
  });

  const sourceSelect = make("select", { id: "offgrid-translate-source", "aria-label": "From language" }, [
    make("option", { value: "en", text: "English" }),
    make("option", { value: "es", text: "Español" }),
  ]);
  const targetSelect = make("select", { id: "offgrid-translate-target", "aria-label": "To language" }, [
    make("option", { value: "es", text: "Español" }),
    make("option", { value: "en", text: "English" }),
  ]);
  const swapButton = make("button", { id: "offgrid-translate-swap", type: "button", class: "offgrid-secondary", text: "Swap", title: "Swap languages" });
  const languageRow = make("div", { class: "offgrid-translate-languages" }, [
    make("label", {}, ["From", sourceSelect]),
    swapButton,
    make("label", {}, ["To", targetSelect]),
  ]);
  const modelInput = make("input", {
    id: "offgrid-translate-model",
    type: "text",
    placeholder: "default local model",
    autocomplete: "off",
    spellcheck: "false",
    "aria-label": "Local model name",
  });
  const modeSelect = make("select", { id: "offgrid-translate-mode", "aria-label": "Translation mode" }, [
    make("option", { value: "text", text: "Text" }),
    make("option", { value: "mesh", text: "Mesh text (short)" }),
  ]);
  const optionsRow = make("div", { class: "offgrid-translate-options" }, [
    make("label", {}, ["Model", modelInput]),
    make("label", {}, ["Mode", modeSelect]),
  ]);

  const verification = make("p", { id: "offgrid-translate-verification", class: "offgrid-translate-verification", role: "status", "aria-live": "polite", text: "Checking language verification…" });

  const inputBox = make("textarea", {
    id: "offgrid-translate-input",
    rows: "3",
    maxlength: "1200",
    placeholder: "Type or paste a short message…",
    "aria-label": "Text to translate",
  });
  const counter = make("span", { id: "offgrid-translate-counter", class: "offgrid-translate-counter", text: "0 characters" });
  const translateButton = make("button", { id: "offgrid-translate-run", type: "submit", text: "Translate" });
  const clearButton = make("button", { id: "offgrid-translate-clear", type: "button", class: "offgrid-secondary", text: "Clear" });
  const form = make("form", { id: "offgrid-translate-form", class: "offgrid-translate-form" }, [
    inputBox,
    make("div", { class: "offgrid-translate-row" }, [counter, make("span", { class: "offgrid-translate-spacer" }), clearButton, translateButton]),
  ]);

  const output = make("pre", { id: "offgrid-translate-output", class: "offgrid-translate-output", tabindex: "0", hidden: true });
  const speakButton = make("button", { id: "offgrid-translate-speak", type: "button", class: "offgrid-secondary", text: "Speak translation", hidden: true });
  const recordButton = make("button", { id: "offgrid-translate-record", type: "button", text: "Voice: record", "aria-pressed": "false" });
  const stopSpeakButton = make("button", { id: "offgrid-translate-stop", type: "button", class: "offgrid-secondary", text: "Stop audio", hidden: true });
  const voiceRow = make("div", { class: "offgrid-translate-row offgrid-translate-voice" }, [recordButton, speakButton, stopSpeakButton]);
  const voiceNote = make("p", {
    class: "offgrid-translate-note",
    text: "Voice uses the local phone helper (transcribe, translate, speak). Start it with sh scripts/termux_voice.sh. If the helper is off, browser speech is the fallback. Voice accuracy is not verified until a proof runs.",
  });
  const errorBox = make("p", { id: "offgrid-translate-error", class: "offgrid-translate-error", role: "alert", hidden: true });
  const phraseHead = make("p", { class: "offgrid-translate-subhead", text: "Emergency phrasebook (human-written text, not a model check)" });
  const phraseList = make("div", { id: "offgrid-translate-phrasebook", class: "offgrid-translate-phrasebook" }, [
    make("p", { class: "offgrid-translate-note", text: "Loading phrasebook…" }),
  ]);

  const panel = make("div", { id: "offgrid-translate", hidden: true }, [
    head,
    lede,
    languageRow,
    optionsRow,
    verification,
    form,
    output,
    voiceRow,
    voiceNote,
    errorBox,
    phraseHead,
    phraseList,
  ]);
  badge.appendChild(panel);

  // Safe, local-only helpers.
  const setStatus = (value) => {
    if (statusLine.textContent !== value) statusLine.textContent = value;
  };
  const showError = (message) => {
    errorBox.textContent = message || "";
    if (message) errorBox.removeAttribute("hidden");
    else errorBox.setAttribute("hidden", "");
  };
  const byteLength = (text) => {
    if (window.TextEncoder) return new window.TextEncoder().encode(text).length;
    return unescape(encodeURIComponent(text)).length;
  };
  const inputText = () => String(inputBox.value || "").trim();
  const updateCounter = () => {
    const text = inputText();
    const bytes = byteLength(text);
    const mode = modeSelect.value === "mesh" ? "mesh" : "text";
    counter.textContent = mode === "mesh"
      ? bytes + " / " + MESH_LIMIT + " bytes"
      : text.length + " characters";
    counter.dataset.over = mode === "mesh" && bytes > MESH_LIMIT ? "true" : "false";
  };
  const refreshModeOptions = (modes) => {
    if (!Array.isArray(modes) || !modes.length) return;
    const wanted = modes.filter((item) => item && (item.id === "text" || item.id === "mesh"));
    if (!wanted.length) return;
    const current = modeSelect.value;
    modeSelect.replaceChildren();
    wanted.forEach((item) => {
      modeSelect.appendChild(make("option", {
        value: item.id,
        text: item.id === "mesh" ? "Mesh text (short)" : "Text",
      }));
    });
    modeSelect.value = wanted.some((item) => item.id === current) ? current : wanted[0].id;
    updateCounter();
  };

  // Local voice helper (phone hub runs it on loopback only).
  const speechAvailable = () => Boolean(window.speechSynthesis && window.SpeechSynthesisUtterance);
  let speakingToken = 0;
  let localAudio = null;
  let localAudioUrl = "";
  let recorder = null;
  let recordStream = null;
  let recordChunks = [];
  let recording = false;

  const stopAudio = () => {
    speakingToken += 1;
    if (speechAvailable()) {
      try { window.speechSynthesis.cancel(); } catch (error) { /* ignore */ }
    }
    if (localAudio) {
      try { localAudio.pause(); } catch (error) { /* ignore */ }
      localAudio = null;
    }
    if (localAudioUrl) {
      try { URL.revokeObjectURL(localAudioUrl); } catch (error) { /* ignore */ }
      localAudioUrl = "";
    }
    stopSpeakButton.hidden = true;
  };

  const speakLocal = async (text, lang, token) => {
    const response = await fetch(SPEECH_URL, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, lang }),
    });
    if (token !== speakingToken) return false;
    if (!response.ok) {
      let payload = {};
      try { payload = await response.json(); } catch (error) { /* status text below */ }
      throw new Error(payload.detail || payload.error || "the local voice helper returned " + response.status);
    }
    const blob = await response.blob();
    if (token !== speakingToken) return false;
    stopAudio();
    speakingToken = token;
    const url = URL.createObjectURL(blob);
    localAudioUrl = url;
    const audio = new Audio(url);
    localAudio = audio;
    stopSpeakButton.hidden = false;
    await new Promise((resolve, reject) => {
      const cleanup = () => {
        if (localAudio === audio) localAudio = null;
        if (localAudioUrl === url) localAudioUrl = "";
        try { URL.revokeObjectURL(url); } catch (error) { /* ignore */ }
        resolve();
      };
      audio.onended = cleanup;
      audio.onerror = () => { cleanup(); reject(new Error("the local audio could not play")); };
      audio.play().catch((error) => { cleanup(); reject(error); });
    });
    return true;
  };

  const speakBrowser = (text, lang) => {
    if (!speechAvailable()) return false;
    try {
      window.speechSynthesis.cancel();
      const utterance = new window.SpeechSynthesisUtterance(text);
      utterance.lang = lang === "es" ? "es-ES" : "en-US";
      utterance.rate = 0.95;
      window.speechSynthesis.speak(utterance);
      return true;
    } catch (error) {
      return false;
    }
  };

  const speakText = async (text, lang) => {
    const cleaned = String(text || "").trim();
    if (!cleaned) {
      showError("There is no translated text to speak.");
      return;
    }
    stopAudio();
    const token = speakingToken;
    try {
      await speakLocal(cleaned, lang, token);
      return;
    } catch (error) {
      if (token !== speakingToken) return;
    }
    if (speakBrowser(cleaned, lang)) {
      stopSpeakButton.hidden = false;
      voiceNote.textContent = "Local voice helper was not ready, so the browser voice is reading the translation. The browser voice may use its own network service. Start sh scripts/termux_voice.sh for local speech.";
      return;
    }
    showError("Speech failed. The text is shown above. Start the local voice helper with sh scripts/termux_voice.sh, or read the text.");
  };

  const encodeWav = (samples, sampleRate) => {
    const buffer = new ArrayBuffer(44 + samples.length * 2);
    const view = new DataView(buffer);
    const write = (offset, value) => {
      for (let index = 0; index < value.length; index += 1) {
        view.setUint8(offset + index, value.charCodeAt(index));
      }
    };
    write(0, "RIFF");
    view.setUint32(4, 36 + samples.length * 2, true);
    write(8, "WAVE");
    write(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    write(36, "data");
    view.setUint32(40, samples.length * 2, true);
    let offset = 44;
    for (let index = 0; index < samples.length; index += 1) {
      const sample = Math.max(-1, Math.min(1, samples[index]));
      view.setInt16(offset, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
      offset += 2;
    }
    return new Blob([buffer], { type: "audio/wav" });
  };

  const toWav = async (blob) => {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    const OfflineClass = window.OfflineAudioContext || window.webkitOfflineAudioContext;
    if (!AudioContextClass || !OfflineClass) throw new Error("this browser cannot resample audio");
    const context = new AudioContextClass();
    let decoded;
    try {
      decoded = await context.decodeAudioData(await blob.arrayBuffer());
    } finally {
      if (context.close) await context.close();
    }
    const rate = 16000;
    const frames = Math.max(1, Math.ceil(decoded.duration * rate));
    const offline = new OfflineClass(1, frames, rate);
    const source = offline.createBufferSource();
    source.buffer = decoded;
    source.connect(offline.destination);
    source.start();
    const rendered = await offline.startRendering();
    return encodeWav(rendered.getChannelData(0), rate);
  };

  const setRecording = (value) => {
    recording = Boolean(value);
    recordButton.textContent = recording ? "Voice: stop and translate" : "Voice: record";
    recordButton.setAttribute("aria-pressed", recording ? "true" : "false");
  };

  const stopRecordingTracks = () => {
    if (recordStream) {
      recordStream.getTracks().forEach((track) => track.stop());
      recordStream = null;
    }
    recorder = null;
  };

  const startRecording = async () => {
    showError("");
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
      showError("This browser cannot record audio. Type the text instead.");
      return;
    }
    try {
      recordStream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, sampleRate: 16000, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      recordChunks = [];
      recorder = new window.MediaRecorder(recordStream);
      recorder.addEventListener("dataavailable", (event) => {
        if (event.data && event.data.size) recordChunks.push(event.data);
      });
      recorder.addEventListener("stop", finishRecording);
      recorder.start();
      setRecording(true);
      setStatus("recording");
      voiceNote.textContent = "Recording. Speak, then tap Stop and translate. Audio stays on this local network.";
    } catch (error) {
      stopRecordingTracks();
      setRecording(false);
      showError("Microphone could not start: " + (error && error.message ? error.message : error) + ". Type the text instead.");
    }
  };

  const blobToBase64 = (blob) =>
    new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const value = String(reader.result || "");
        const comma = value.indexOf(",");
        resolve(comma >= 0 ? value.slice(comma + 1) : value);
      };
      reader.onerror = () => reject(new Error("the browser could not read the recording"));
      reader.readAsDataURL(blob);
    });

  const finishRecording = async () => {
    const chunks = recordChunks;
    recordChunks = [];
    stopRecordingTracks();
    setRecording(false);
    if (!chunks.length) {
      showError("No audio was recorded. Tap Voice: record and speak, then stop.");
      setStatus("ready");
      return;
    }
    setStatus("transcribing");
    translateButton.disabled = true;
    try {
      const wav = await toWav(new Blob(chunks, { type: chunks[0].type || "audio/webm" }));
      const audioBase64 = await blobToBase64(wav);
      const response = await fetch(TRANSCRIBE_URL, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ audio_base64: audioBase64, lang: sourceSelect.value }),
      });
      let payload = {};
      try { payload = await response.json(); } catch (error) { /* status text below */ }
      if (!response.ok) {
        throw new Error(payload.detail || payload.error || "the local voice helper returned " + response.status);
      }
      const text = String(payload.text || "").trim();
      if (!text) throw new Error("the local helper heard no speech");
      inputBox.value = text;
      updateCounter();
      voiceNote.textContent = "Transcribed locally. Translating now. Check the text: voice accuracy is not verified until a proof runs.";
      await runTranslation(true);
    } catch (error) {
      setStatus("ready");
      showError("Local voice failed: " + (error && error.message ? error.message : error) + ". Start the helper with sh scripts/termux_voice.sh, or type the text.");
    } finally {
      translateButton.disabled = false;
    }
  };

  // Status / verification.
  let statusLoaded = false;
  const describeLanguages = (languages) => {
    if (!Array.isArray(languages)) return "Language status is not available.";
    const lines = [];
    languages.forEach((item) => {
      if (!item || !item.code) return;
      const name = item.native_name || item.name || item.code;
      if (item.role === "base") {
        lines.push(name + ": base language.");
        return;
      }
      if (item.verified === true) {
        const proof = item.proof || {};
        const accuracy = proof.accuracy && proof.accuracy.total
          ? " " + proof.accuracy.passed + "/" + proof.accuracy.total + " spot-checks."
          : "";
        lines.push(name + ": verified on this device." + accuracy + " This is a spot-check, not a guarantee for every sentence.");
      } else {
        let reason = "No proof is saved for this device.";
        if (item.reason === "proof_is_for_another_device") reason = "The saved proof is for another device.";
        else if (item.reason === "proof_failed") reason = "The saved proof did not pass.";
        lines.push(name + ": NOT verified on this device. Translation is a draft. " + reason + " Run offgrid translate proof on this device after the model check.");
      }
    });
    return lines.join(" ");
  };

  const renderPhrasebook = (book) => {
    phraseList.replaceChildren();
    if (!book || !Array.isArray(book.phrases) || !book.phrases.length) {
      phraseList.appendChild(make("p", { class: "offgrid-translate-note", text: "No phrasebook entries." }));
      return;
    }
    (book.categories || []).forEach((category) => {
      const items = book.phrases.filter((item) => item && item.category === category.id);
      if (!items.length) return;
      phraseList.appendChild(make("p", { class: "offgrid-translate-phrase-group", text: category.label || category.id }));
      items.forEach((item) => {
        const useButton = make("button", { type: "button", class: "offgrid-secondary", text: "Use English", "data-phrase": item.id });
        useButton.addEventListener("click", () => {
          inputBox.value = String(item.en || "");
          sourceSelect.value = "en";
          targetSelect.value = "es";
          updateCounter();
          output.textContent = String(item.es || "");
          output.hidden = false;
          speakButton.hidden = false;
          showError("");
          refreshVerification();
        });
        const speakPhrase = make("button", { type: "button", class: "offgrid-secondary", text: "Speak Spanish", "data-speak-phrase": item.id });
        speakPhrase.addEventListener("click", () => speakText(String(item.es || ""), "es"));
        const row = make("div", { class: "offgrid-translate-phrase" }, [
          make("div", { class: "offgrid-translate-phrase-text" }, [
            make("strong", { text: String(item.es || "") }),
            make("span", { text: String(item.en || "") }),
          ]),
          make("div", { class: "offgrid-translate-row" }, [useButton, speakPhrase]),
        ]);
        phraseList.appendChild(row);
      });
    });
    phraseList.appendChild(make("p", { class: "offgrid-translate-note", text: "Phrasebook text is human-written for this offline app. Rough pronunciation guides are not a substitute for a local speaker." }));
  };

  let languagesCache = [];
  const refreshVerification = () => {
    const target = targetSelect.value;
    const targetRow = languagesCache.find((item) => item && item.code === target);
    if (!targetRow) {
      verification.textContent = "Checking language verification…";
      return;
    }
    if (targetRow.verified === true) {
      verification.dataset.state = "verified";
      verification.textContent = (targetRow.native_name || LANGUAGE_NAMES[target] || target) + ": verified on this device by saved proof. Spot-check only.";
    } else {
      verification.dataset.state = "unverified";
      const why = targetRow.reason === "proof_is_for_another_device"
        ? "Saved proof is for another device."
        : "No passing proof is saved for this device.";
      verification.textContent = (targetRow.native_name || LANGUAGE_NAMES[target] || target) + ": NOT verified on this device. Translation is a draft. " + why + " Run: offgrid translate proof --model-file <model.gguf>";
    }
  };

  const loadStatus = async () => {
    setStatus("checking");
    try {
      const response = await fetch(STATUS_URL + "?lang=en", {
        method: "GET",
        credentials: "same-origin",
        cache: "no-store",
        headers: { Accept: "application/json" },
      });
      let data = {};
      try { data = await response.json(); } catch (error) { data = {}; }
      if (!response.ok) {
        throw new Error(data.error && data.error.message ? data.error.message : "status failed with " + response.status);
      }
      statusLoaded = true;
      languagesCache = Array.isArray(data.languages) ? data.languages : [];
      verification.title = describeLanguages(languagesCache);
      refreshVerification();
      refreshModeOptions(data.modes);
      renderPhrasebook(data.phrasebook);
      setStatus("ready");
    } catch (error) {
      statusLoaded = false;
      setStatus("unavailable");
      verification.dataset.state = "unverified";
      verification.textContent = "Language verification status is unavailable. Treat translation as an unverified draft.";
      phraseList.replaceChildren(make("p", { class: "offgrid-translate-note", text: "Phrasebook needs the local Studio status." }));
      showError("Translation status did not load: " + (error && error.message ? error.message : error) + ".");
    }
  };

  // Translation request.
  const runTranslation = async (speakAfter) => {
    showError("");
    const text = inputText();
    if (!text) {
      showError("Type a message to translate.");
      return;
    }
    const mode = modeSelect.value === "mesh" ? "mesh" : "text";
    if (mode === "mesh" && byteLength(text) > MESH_LIMIT) {
      showError("Mesh text is " + byteLength(text) + " bytes. Shorten it to " + MESH_LIMIT + " bytes or fewer.");
      return;
    }
    const source = sourceSelect.value;
    const target = targetSelect.value;
    if (source === target) {
      showError("Choose two different languages.");
      return;
    }
    translateButton.disabled = true;
    setStatus("translating");
    try {
      const response = await fetch(TRANSLATE_URL, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ text, source, target, mode, model: String(modelInput.value || "").trim() }),
      });
      let payload = {};
      try { payload = await response.json(); } catch (error) { payload = {}; }
      if (!response.ok) {
        throw new Error(payload.error && payload.error.message ? payload.error.message : "translation failed with " + response.status);
      }
      output.textContent = String(payload.text || "");
      output.hidden = false;
      output.dataset.mode = payload.mode || mode;
      output.dataset.target = payload.target || target;
      speakButton.hidden = !output.textContent;
      if (payload.verification) {
        const verdict = payload.verification.verified === true
          ? "verified on this device (spot-check only)"
          : "NOT verified on this device; this is a draft";
        verification.dataset.state = payload.verification.verified === true ? "verified" : "unverified";
        verification.textContent = (payload.verification.native_name || LANGUAGE_NAMES[target] || target) + ": " + verdict + ".";
      }
      if (payload.mode === "mesh") {
        counter.textContent = String(payload.bytes || 0) + " / " + MESH_LIMIT + " bytes (mesh)";
      }
      setStatus("done");
      if (speakAfter) await speakText(output.textContent, target);
    } catch (error) {
      setStatus("ready");
      showError(error && error.message ? error.message : "Translation failed.");
    } finally {
      translateButton.disabled = false;
    }
  };

  const toggle = () => {
    const open = panel.hidden;
    panel.hidden = !open;
    button.setAttribute("aria-expanded", open ? "true" : "false");
    button.setAttribute("aria-pressed", open ? "true" : "false");
    if (open && !statusLoaded) loadStatus();
    if (!open) {
      stopAudio();
      if (recording && recorder && recorder.state !== "inactive") {
        try { recorder.stop(); } catch (error) { /* ignore */ }
      }
    }
  };
  button.addEventListener("click", toggle);

  sourceSelect.addEventListener("change", () => {
    if (sourceSelect.value === targetSelect.value) {
      targetSelect.value = sourceSelect.value === "en" ? "es" : "en";
    }
    refreshVerification();
  });
  targetSelect.addEventListener("change", () => {
    if (sourceSelect.value === targetSelect.value) {
      sourceSelect.value = targetSelect.value === "en" ? "es" : "en";
    }
    refreshVerification();
  });
  swapButton.addEventListener("click", () => {
    const from = sourceSelect.value;
    sourceSelect.value = targetSelect.value;
    targetSelect.value = from;
    const old = inputText();
    const translated = String(output.textContent || "").trim();
    if (translated && !output.hidden) {
      inputBox.value = translated;
      output.hidden = true;
      speakButton.hidden = true;
      output.textContent = "";
    } else if (old) {
      inputBox.value = old;
    }
    updateCounter();
    refreshVerification();
  });
  modeSelect.addEventListener("change", updateCounter);
  inputBox.addEventListener("input", updateCounter);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    runTranslation(false);
  });
  clearButton.addEventListener("click", () => {
    inputBox.value = "";
    output.textContent = "";
    output.hidden = true;
    speakButton.hidden = true;
    stopAudio();
    updateCounter();
    showError("");
  });
  speakButton.addEventListener("click", () => speakText(output.textContent, output.dataset.target || targetSelect.value));
  stopSpeakButton.addEventListener("click", stopAudio);
  recordButton.addEventListener("click", () => {
    if (recording && recorder && recorder.state !== "inactive") {
      try { recorder.stop(); } catch (error) { finishRecording(); }
      return;
    }
    startRecording();
  });
})();
