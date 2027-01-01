/* OffGrid Studio: hands-free voice chat with a wake word, independent of the chat bundle. */
(() => {
  "use strict";

  const badge = document.getElementById("offgrid-badge");
  const actions = badge && badge.querySelector(".offgrid-actions");
  if (!badge || !actions) return;
  const I18N = window.OffGridI18n;
  const tr = (value) => (I18N ? I18N.t(value) : value);
  const isEs = () => Boolean(I18N && I18N.lang() === "es");

  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const speechSupported = Boolean(SpeechRecognition);
  const synthSupported = Boolean(window.speechSynthesis && window.SpeechSynthesisUtterance);
  const WAKE_PATTERN = /\bhey[\s,]+(?:off[\s-]*grid|studio|hub)\b[\s,.;:!?…-]*/i;
  const CHAT_ENDPOINT = /\/v1\/chat\/completions(?:[?#]|$)/;
  const LOCAL_VOICE_URL = "http://127.0.0.1:8100";
  const LOCAL_STT_URL = LOCAL_VOICE_URL + "/transcribe";
  const LOCAL_TTS_URL = LOCAL_VOICE_URL + "/tts";
  const LOCAL_WAKE_HEALTH = LOCAL_VOICE_URL + "/health";
  const LOCAL_TTS_HEALTH = LOCAL_WAKE_HEALTH;
  const LOCAL_WAKE_START = LOCAL_VOICE_URL + "/wake/start";
  const LOCAL_WAKE_CHUNK = LOCAL_VOICE_URL + "/wake/chunk";
  const LOCAL_WAKE_END = LOCAL_VOICE_URL + "/wake/end";
  const LOCAL_WAKE_RATE = 16000;

  const button = document.createElement("button");
  button.id = "offgrid-voice-toggle";
  button.type = "button";
  button.textContent = tr("Voice");
  button.title = tr("Voice chat: say “Hey OffGrid”");
  button.setAttribute("aria-controls", "offgrid-voice");
  button.setAttribute("aria-expanded", "false");
  button.setAttribute("aria-pressed", "false");
  const logout = document.getElementById("offgrid-logout");
  actions.insertBefore(button, logout || null);

  const panel = document.createElement("div");
  panel.id = "offgrid-voice";
  panel.hidden = true;
  panel.innerHTML = isEs()
    ? '<div class="offgrid-voice-head"><strong>Chat de voz</strong>' +
      '<span id="offgrid-voice-status" role="status" aria-live="polite">apagado</span></div>' +
      '<p class="offgrid-voice-lede">Toque <b>Activación local</b> para el modelo del teléfono y diga ' +
      '<b>«Hey OffGrid»</b>. O toque <b>Empezar a escuchar</b> para la voz de Chrome con ' +
      '<b>«Hey OffGrid»</b> o <b>«Hey Studio»</b>. La respuesta se lee en voz alta.</p>' +
      '<div class="offgrid-voice-actions">' +
      '<button id="offgrid-voice-start" type="button">Empezar a escuchar</button>' +
      '<button id="offgrid-voice-stop" type="button" hidden>Detener</button>' +
      '<button id="offgrid-voice-local" type="button" disabled>Habla local</button>' +
      '<button id="offgrid-voice-wake" type="button" aria-pressed="false" disabled>Activación local</button>' +
      "</div>" +
      '<label class="offgrid-voice-check"><input id="offgrid-voice-speak" type="checkbox" checked> Leer respuestas en voz alta</label>' +
      '<p id="offgrid-voice-note" class="offgrid-voice-note">La voz usa el servicio de voz de este navegador. ' +
      "Puede necesitar conexión de red. El chat de texto sigue disponible.</p>" +
      '<p id="offgrid-voice-local-note" class="offgrid-voice-note">Habla local envía un mensaje grabado ' +
      "al ayudante de voz de Termux en este teléfono. Inícielo con " +
      "<code>sh scripts/termux_voice.sh</code>. La activación local oye «Hey OffGrid» en el teléfono; " +
      "la voz de Chrome queda como alternativa.</p>" +
      '<p id="offgrid-voice-tts-note" class="offgrid-voice-note">La voz de respuesta local usa el modelo de voz ' +
      "del teléfono cuando el ayudante está listo. La voz del navegador queda como alternativa.</p>" +
      '<p id="offgrid-voice-wake-note" class="offgrid-voice-note">La activación local necesita el modelo pequeño de palabras clave. ' +
      "Después de oír la palabra de activación, diga su mensaje y pulse <b>Detener y enviar</b>.</p>" +
      '<p id="offgrid-voice-error" class="offgrid-voice-error" role="alert" hidden></p>'
    : '<div class="offgrid-voice-head"><strong>Voice chat</strong>' +
      '<span id="offgrid-voice-status" role="status" aria-live="polite">off</span></div>' +
      '<p class="offgrid-voice-lede">Tap <b>Local wake</b> for the phone model and say ' +
      '<b>“Hey OffGrid”</b>. Or tap <b>Start listening</b> for Chrome speech with ' +
      '<b>“Hey OffGrid”</b> or <b>“Hey Studio”</b>. The reply is read aloud.</p>' +
      '<div class="offgrid-voice-actions">' +
      '<button id="offgrid-voice-start" type="button">Start listening</button>' +
      '<button id="offgrid-voice-stop" type="button" hidden>Stop</button>' +
      '<button id="offgrid-voice-local" type="button" disabled>Local talk</button>' +
      '<button id="offgrid-voice-wake" type="button" aria-pressed="false" disabled>Local wake</button>' +
      "</div>" +
      '<label class="offgrid-voice-check"><input id="offgrid-voice-speak" type="checkbox" checked> Speak replies</label>' +
      '<p id="offgrid-voice-note" class="offgrid-voice-note">Voice uses this browser\'s speech service. ' +
      "It may need a network connection. Text chat stays available.</p>" +
      '<p id="offgrid-voice-local-note" class="offgrid-voice-note">Local talk sends one recorded message ' +
      "to the Termux voice helper on this phone. Start it with " +
      "<code>sh scripts/termux_voice.sh</code>. Local wake hears “Hey OffGrid” on the phone; " +
      "Chrome speech stays the fallback.</p>" +
      '<p id="offgrid-voice-tts-note" class="offgrid-voice-note">Local reply speech uses the phone\'s ' +
      "speech model when the helper is ready. Browser speech stays the fallback.</p>" +
      '<p id="offgrid-voice-wake-note" class="offgrid-voice-note">Local wake needs the small keyword model. ' +
      "After it hears the wake word, speak your message and tap <b>Stop and send</b>.</p>" +
      '<p id="offgrid-voice-error" class="offgrid-voice-error" role="alert" hidden></p>';
  badge.appendChild(panel);
  if (I18N && isEs()) I18N.observe(panel);

  const status = document.getElementById("offgrid-voice-status");
  const startButton = document.getElementById("offgrid-voice-start");
  const stopButton = document.getElementById("offgrid-voice-stop");
  const localButton = document.getElementById("offgrid-voice-local");
  const wakeButton = document.getElementById("offgrid-voice-wake");
  const canLocalTalk = Boolean(
    navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder
  );
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  const canLocalWake = Boolean(
    canLocalTalk &&
      AudioContextClass &&
      typeof AudioContextClass.prototype.createScriptProcessor === "function" &&
      typeof window.fetch === "function"
  );
  const speakCheck = document.getElementById("offgrid-voice-speak");
  const note = document.getElementById("offgrid-voice-note");
  const errorBox = document.getElementById("offgrid-voice-error");

  let active = false;
  let speaking = false;
  let paused = false;
  let awaitingCommand = false;
  let recognitionActive = false;
  let recognition = null;
  let restartTimer = 0;
  let responseTimer = 0;
  let speechToken = 0;
  let wakeLock = null;
  let speakReplies = synthSupported;
  // One object owns every part of local talk. A session stays after its
  // recorder stops; a one-off recording is removed when it finishes.
  let localTalk = null;
  let localTtsReady = false;
  let localTtsBackend = "";
  let localTtsChecked = false;
  let localTtsPromise = null;
  let localAudio = null;
  let localAudioUrl = "";
  let speakChoiceTouched = false;
  const localSession = () => Boolean(localTalk && localTalk.session);
  const localBusy = () => Boolean(localTalk && localTalk.busy);
  let wakeActive = false;
  let wakeStarting = false;
  let wakeStartToken = 0;
  let wakeStream = null;
  let wakeContext = null;
  let wakeSource = null;
  let wakeProcessor = null;
  let wakeMute = null;
  let wakeSession = "";
  let wakeBuffer = [];
  let wakeBufferSamples = 0;
  let wakeQueue = [];
  let wakeSending = false;

  const setStatus = (value) => {
    const label = tr(value);
    if (status && status.textContent !== label) status.textContent = label;
  };

  const showError = (message) => {
    if (!errorBox) return;
    errorBox.textContent = message || "";
    if (message) errorBox.removeAttribute("hidden");
    else errorBox.setAttribute("hidden", "");
  };

  const setNote = (message) => {
    if (note && message) note.textContent = message;
  };

  const stopLocalAudio = () => {
    if (localAudio) {
      const audio = localAudio;
      localAudio = null;
      audio.onended = null;
      audio.onerror = null;
      try {
        audio.pause();
      } catch (error) {
        // The audio may already be stopped.
      }
    }
    if (localAudioUrl) {
      const url = localAudioUrl;
      localAudioUrl = "";
      try {
        URL.revokeObjectURL(url);
      } catch (error) {
        // Nothing else to release.
      }
    }
  };

  const refreshLocalTts = async () => {
    if (typeof window.fetch !== "function") return false;
    if (localTtsPromise) return localTtsPromise;
    localTtsPromise = (async () => {
      try {
        const response = await fetch(LOCAL_TTS_HEALTH);
        let payload = {};
        try {
          payload = await response.json();
        } catch (error) {
          // The status below handles a non-JSON reply.
        }
        const tts = (payload && payload.tts) || {};
        localTtsReady = Boolean(response.ok && tts.ok);
        localTtsBackend = tts.backend || "";
        if (localTtsReady) {
          setNote(
            (localTtsBackend === "mock"
              ? "Local reply speech is in test mode."
              : "Local reply speech reads replies on this phone.") +
              " Browser speech stays the fallback when it is unavailable."
          );
          if (!speakChoiceTouched) {
            speakCheck.disabled = false;
            speakReplies = true;
            speakCheck.checked = true;
          }
        }
      } catch (error) {
        localTtsReady = false;
        localTtsBackend = "";
      } finally {
        localTtsChecked = true;
        localTtsPromise = null;
      }
      return localTtsReady;
    })();
    return localTtsPromise;
  };

  const otherToggles = [
    "offgrid-team-toggle",
    "offgrid-models-toggle",
    "offgrid-home-toggle",
    "offgrid-training-toggle",
    "offgrid-phone-toggle",
    "offgrid-guides-toggle",
  ];
  const otherPanels = [
    "offgrid-team",
    "offgrid-models",
    "offgrid-home",
    "offgrid-training",
    "offgrid-phone",
    "offgrid-guides",
  ];

  const closeVoicePanel = () => {
    panel.setAttribute("hidden", "");
    button.setAttribute("aria-expanded", "false");
  };

  const openVoicePanel = () => {
    for (const id of otherPanels) {
      const target = document.getElementById(id);
      if (target) target.setAttribute("hidden", "");
    }
    for (const id of otherToggles) {
      const target = document.getElementById(id);
      if (target) target.setAttribute("aria-expanded", "false");
    }
    panel.removeAttribute("hidden");
    button.setAttribute("aria-expanded", "true");
  };

  for (const id of otherToggles) {
    const target = document.getElementById(id);
    if (!target) continue;
    target.addEventListener("click", () => {
      if (!panel.hasAttribute("hidden")) closeVoicePanel();
    });
  }

  button.addEventListener("click", (event) => {
    event.preventDefault();
    if (panel.hasAttribute("hidden")) openVoicePanel();
    else closeVoicePanel();
  });

  const holdScreen = async () => {
    if ((!active && !wakeActive) || wakeLock || !("wakeLock" in navigator)) return;
    let lock = null;
    try {
      lock = await navigator.wakeLock.request("screen");
    } catch (error) {
      return;
    }
    if (!active && !wakeActive) {
      try {
        lock.release();
      } catch (error) {
        // The page stopped while the lock request was pending.
      }
      return;
    }
    wakeLock = lock;
    wakeLock.addEventListener("release", () => {
      wakeLock = null;
    });
  };

  const releaseScreen = () => {
    if (!wakeLock) return;
    const lock = wakeLock;
    wakeLock = null;
    try {
      Promise.resolve(lock.release()).catch(() => {});
    } catch (error) {
      // The page may already be hidden; there is nothing else to release.
    }
  };

  const abortRecognition = () => {
    if (!recognition) return;
    try {
      recognition.abort();
    } catch (error) {
      // An already stopped recognizer has nothing to abort.
    }
  };

  const scheduleRestart = () => {
    if (!active || speaking || paused) return;
    window.clearTimeout(restartTimer);
    restartTimer = window.setTimeout(() => {
      restartTimer = 0;
      if (active && !speaking && !paused && !recognitionActive) startRecognition();
    }, 300);
  };

  const findComposer = () => {
    const selectors = [
      'form [data-slot="input-area"] textarea',
      'form textarea',
      'textarea[placeholder*="message" i]',
      "textarea",
    ];
    for (const selector of selectors) {
      for (const element of document.querySelectorAll(selector)) {
        if (element.disabled || element.readOnly) continue;
        if (element.offsetParent === null && element.getClientRects().length === 0) continue;
        return element;
      }
    }
    return null;
  };

  const setComposerValue = (element, value) => {
    const descriptor = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value");
    if (descriptor && descriptor.set) descriptor.set.call(element, value);
    else element.value = value;
    element.dispatchEvent(new Event("input", { bubbles: true }));
    element.dispatchEvent(new Event("change", { bubbles: true }));
  };

  const submitComposer = (element) => {
    const form = element.closest("form");
    if (form) {
      try {
        if (typeof form.requestSubmit === "function") {
          form.requestSubmit();
          return true;
        }
      } catch (error) {
        // Fall through to the submit event and the button lookup.
      }
      try {
        form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
        return true;
      } catch (error) {
        // Fall through to the button lookup.
      }
    }
    const scope = element.parentElement || document;
    const send =
      scope.querySelector('button[type="submit"], button[aria-label*="send" i], button[title*="send" i]') ||
      document.querySelector('button[type="submit"], button[aria-label*="send" i], button[title*="send" i]');
    if (!send) return false;
    send.click();
    return true;
  };

  function resumeAfterResponse() {
    window.clearTimeout(responseTimer);
    responseTimer = 0;
    if (!active || speaking) return;
    paused = false;
    localButton.disabled = !canLocalTalk;
    if (localSession()) {
      setStatus("Local talk ready");
      return;
    }
    setStatus("Listening for “Hey OffGrid”");
    if (!recognitionActive) scheduleRestart();
  }

  function submitCommand(value) {
    const message = String(value || "").trim();
    if (!message) return;
    awaitingCommand = false;
    const composer = findComposer();
    if (!composer) {
      showError(tr("I could not find the chat box. Open the chat and try again."));
      scheduleRestart();
      return;
    }
    paused = true;
    window.clearTimeout(restartTimer);
    restartTimer = 0;
    abortRecognition();
    setStatus("Sending…");
    setComposerValue(composer, message);
    window.setTimeout(() => {
      if (!active) return;
      if (!submitComposer(composer)) {
        showError(tr("I could not send that. Tap the send button, or type it in the chat."));
        resumeAfterResponse();
        return;
      }
      setStatus("Thinking…");
      window.clearTimeout(responseTimer);
      responseTimer = window.setTimeout(() => {
        if (active && paused) {
          showError(tr("The reply is taking a while. Listening again."));
          resumeAfterResponse();
        }
      }, 180000);
    }, 40);
  }

  function cleanForSpeech(value) {
    return String(value || "")
      .replace(/```[\s\S]*?```/g, " Code block omitted. ")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/!\[[^\]]*\]\([^)]*\)/g, " ")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
      .replace(/<[^>]+>/g, " ")
      .replace(/(^|\s)[-*•]\s+/g, " ")
      .replace(/[*_~#>]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function speakBrowserReply(readable, token) {
    if (!synthSupported) return false;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(readable);
    utterance.lang =
      (recognition && recognition.lang) || document.documentElement.lang || navigator.language || "en-US";
    const finish = () => {
      if (token !== speechToken) return;
      speaking = false;
      if (active) resumeAfterResponse();
    };
    utterance.onend = finish;
    utterance.onerror = finish;
    setStatus("Speaking…");
    try {
      window.speechSynthesis.speak(utterance);
    } catch (error) {
      finish();
    }
    return true;
  }

  async function speakLocalReply(readable, token) {
    stopLocalAudio();
    const response = await fetch(LOCAL_TTS_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: readable }),
    });
    if (token !== speechToken) return false;
    if (!response.ok) {
      let payload = {};
      try {
        payload = await response.json();
      } catch (error) {
        // The status below explains a non-JSON failure.
      }
      throw new Error(
        payload.detail || payload.error || "the local speech helper returned " + response.status
      );
    }
    const blob = await response.blob();
    if (token !== speechToken) return false;
    stopLocalAudio();
    const url = URL.createObjectURL(blob);
    localAudioUrl = url;
    const audio = new Audio(url);
    localAudio = audio;
    return await new Promise((resolve, reject) => {
      const cleanup = () => {
        if (localAudio === audio) localAudio = null;
        if (localAudioUrl === url) {
          localAudioUrl = "";
          try {
            URL.revokeObjectURL(url);
          } catch (error) {
            // Nothing else to release.
          }
        }
      };
      audio.onended = () => {
        cleanup();
        resolve(true);
      };
      audio.onerror = () => {
        cleanup();
        reject(new Error("the local speech audio could not play"));
      };
      try {
        const started = audio.play();
        if (started && typeof started.catch === "function") {
          started.catch((error) => {
            cleanup();
            reject(error);
          });
        }
      } catch (error) {
        cleanup();
        reject(error);
      }
    });
  }

  async function speakReply(value) {
    if (!active) return;
    const readable = cleanForSpeech(value);
    if (!speakReplies || !readable) {
      resumeAfterResponse();
      return;
    }
    if (!localTtsChecked) await refreshLocalTts();
    if (!active) return;
    if (!synthSupported && !localTtsReady) {
      resumeAfterResponse();
      return;
    }
    paused = true;
    speaking = true;
    abortRecognition();
    const token = ++speechToken;
    if (synthSupported) window.speechSynthesis.cancel();
    stopLocalAudio();
    setStatus("Speaking…");
    if (localTtsReady) {
      try {
        const played = await speakLocalReply(readable, token);
        if (token !== speechToken) return;
        if (played) {
          speaking = false;
          if (active) resumeAfterResponse();
          return;
        }
      } catch (error) {
        if (token !== speechToken) return;
        localTtsReady = false;
        localTtsChecked = false;
        if (!synthSupported) {
          showError(
            "Local speech failed: " +
              (error && error.message ? error.message : error) +
              ". The reply stays in the chat."
          );
          speaking = false;
          if (active) resumeAfterResponse();
          return;
        }
        setNote(
          "Local speech was unavailable (" +
            (error && error.message ? error.message : error) +
            "). Using browser speech instead."
        );
      }
    }
    if (synthSupported) {
      speakBrowserReply(readable, token);
    } else {
      speaking = false;
      if (active) resumeAfterResponse();
    }
  }

  async function captureAssistant(response) {
    const contentType = (response.headers.get("content-type") || "").toLowerCase();
    let full = "";
    if (contentType.includes("text/event-stream") && response.body) {
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let done = false;
      while (!done) {
        const chunk = await reader.read();
        done = chunk.done;
        if (chunk.value) buffer += decoder.decode(chunk.value, { stream: !done });
        const lines = buffer.split("\n");
        buffer = done ? "" : lines.pop() || "";
        for (const line of lines) {
          if (!line.startsWith("data:")) continue;
          const data = line.slice(5).trim();
          if (!data) continue;
          if (data === "[DONE]") {
            done = true;
            break;
          }
          try {
            const parsed = JSON.parse(data);
            const choice = parsed.choices && parsed.choices[0];
            const content = choice && (choice.delta ? choice.delta.content : choice.message ? choice.message.content : null);
            if (typeof content === "string") full += content;
          } catch (error) {
            // A partial SSE line is not fatal; the next chunk may complete it.
          }
        }
      }
    } else {
      try {
        const parsed = await response.json();
        const choice = parsed.choices && parsed.choices[0];
        const content = choice && (choice.message ? choice.message.content : choice.text);
        if (typeof content === "string") full = content;
      } catch (error) {
        // The app shows its own response error.
      }
    }
    if (!active) return;
    if (!full.trim()) {
      resumeAfterResponse();
      return;
    }
    speakReply(full);
  }

  function startRecognition() {
    if (!active || paused || speaking || recognitionActive) return;
    if (!recognition) return;
    window.clearTimeout(restartTimer);
    restartTimer = 0;
    try {
      recognition.start();
    } catch (error) {
      if (error && error.name === "InvalidStateError") {
        recognitionActive = false;
        scheduleRestart();
        return;
      }
      stopVoice();
      showError(tr("Voice could not start. Check the microphone permission and try again."));
      setStatus("mic off");
    }
  }

  function fail(message) {
    stopVoice();
    showError(message);
    setStatus("mic off");
  }

  function createRecognition() {
    if (!speechSupported) return null;
    let engine;
    try {
      engine = new SpeechRecognition();
    } catch (error) {
      return null;
    }
    engine.lang = document.documentElement.lang || navigator.language || "en-US";
    engine.continuous = true;
    engine.interimResults = true;
    engine.maxAlternatives = 1;

    engine.onstart = () => {
      recognitionActive = true;
      if (!active) {
        abortRecognition();
        return;
      }
      setStatus("Listening for “Hey OffGrid”");
    };

    engine.onend = () => {
      recognitionActive = false;
      if (active && !speaking && !paused) scheduleRestart();
    };

    engine.onerror = (event) => {
      const code = event && event.error ? event.error : "";
      if (code === "aborted") return;
      if (code === "no-speech") {
        scheduleRestart();
        return;
      }
      if (code === "not-allowed" || code === "service-not-allowed") {
        fail("Microphone access is blocked. Allow the microphone for this page in Chrome, then start again.");
        return;
      }
      if (code === "audio-capture") {
        fail("No microphone was found. Connect a microphone or use the text chat.");
        return;
      }
      if (code === "network") {
        fail("The speech service is unavailable. Check the connection, or use the text chat.");
        return;
      }
      fail("Voice stopped: " + (code || "unknown error") + ".");
    };

    engine.onresult = (event) => {
      if (!active || speaking || paused) return;
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        const transcript = (result[0] && result[0].transcript ? result[0].transcript : "").trim();
        if (!transcript) continue;
        if (awaitingCommand) {
          if (!result.isFinal) {
            setStatus("Listening for your message…");
            continue;
          }
          awaitingCommand = false;
          submitCommand(transcript);
          return;
        }
        const match = WAKE_PATTERN.exec(transcript);
        if (!match) continue;
        if (!result.isFinal) {
          setStatus("Heard the wake word…");
          continue;
        }
        const message = transcript.slice(match.index + match[0].length).trim();
        if (message) {
          submitCommand(message);
          return;
        }
        awaitingCommand = true;
        setStatus("Listening for your message…");
      }
    };

    return engine;
  }

  function encodeWav(samples, sampleRate) {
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
  }

  async function toWav(blob) {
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
  }

  function stopLocalTalk() {
    if (!localTalk || !localTalk.recorder || localTalk.recorder.state === "inactive") return;
    localButton.disabled = true;
    localTalk.recorder.stop();
  }

  function downsampleWake(samples, inputRate, targetRate) {
    if (inputRate === targetRate) return samples;
    const ratio = inputRate / targetRate;
    const length = Math.floor(samples.length / ratio);
    const result = new Float32Array(length);
    for (let index = 0; index < length; index += 1) {
      const start = Math.floor(index * ratio);
      const end = Math.min(samples.length, Math.floor((index + 1) * ratio));
      let sum = 0;
      let count = 0;
      for (let point = start; point < end; point += 1) {
        sum += samples[point];
        count += 1;
      }
      result[index] = count ? sum / count : 0;
    }
    return result;
  }

  function wakePcm16(samples) {
    const buffer = new ArrayBuffer(samples.length * 2);
    const view = new DataView(buffer);
    for (let index = 0; index < samples.length; index += 1) {
      const sample = Math.max(-1, Math.min(1, samples[index]));
      view.setInt16(index * 2, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
    }
    return buffer;
  }

  function handleWakeAudio(event) {
    if (!wakeActive || !wakeContext) return;
    const input = event.inputBuffer.getChannelData(0);
    const down = downsampleWake(new Float32Array(input), wakeContext.sampleRate, LOCAL_WAKE_RATE);
    wakeBuffer.push(down);
    wakeBufferSamples += down.length;
    if (wakeBufferSamples < 8000) return;
    const combined = new Float32Array(wakeBufferSamples);
    let offset = 0;
    for (const part of wakeBuffer) {
      combined.set(part, offset);
      offset += part.length;
    }
    wakeBuffer = [];
    wakeBufferSamples = 0;
    sendWakeChunk(wakePcm16(combined));
  }

  function sendWakeChunk(buffer) {
    if (!wakeActive || !wakeSession) return;
    wakeQueue.push(buffer);
    if (wakeQueue.length > 4) wakeQueue.shift();
    pumpWakeQueue();
  }

  function pumpWakeQueue() {
    if (!wakeActive || wakeSending || !wakeSession || !wakeQueue.length) return;
    wakeSending = true;
    const buffer = wakeQueue.shift();
    const session = wakeSession;
    fetch(LOCAL_WAKE_CHUNK, {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream", "X-Offgrid-Wake": session },
      body: buffer,
    })
      .then(async (response) => {
        let payload = {};
        try {
          payload = await response.json();
        } catch (error) {
          // The status below reports a non-JSON failure.
        }
        if (!response.ok) {
          throw new Error(payload.detail || payload.error || "the helper returned " + response.status);
        }
        return payload;
      })
      .then((payload) => {
        if (wakeSession !== session) return;
        wakeSending = false;
        if (!wakeActive) return;
        if (payload.keyword) {
          stopLocalWake(true);
          setStatus(tr("Wake word heard:") + " " + payload.keyword);
          startLocalTalk();
          return;
        }
        pumpWakeQueue();
      })
      .catch((error) => {
        if (wakeSession !== session) return;
        wakeSending = false;
        if (!wakeActive) return;
        stopLocalWake(true);
        showError(
          "Local wake failed: " +
            (error && error.message ? error.message : error) +
            ". Check the helper and the wake model."
        );
      });
  }

  function stopLocalWake(quiet) {
    wakeStartToken += 1;
    wakeStarting = false;
    if (wakeProcessor) {
      wakeProcessor.onaudioprocess = null;
      try {
        wakeProcessor.disconnect();
      } catch (error) {
        // The node may already be disconnected.
      }
    }
    if (wakeMute) {
      try {
        wakeMute.disconnect();
      } catch (error) {
        // The node may already be disconnected.
      }
    }
    if (wakeSource) {
      try {
        wakeSource.disconnect();
      } catch (error) {
        // The source may already be disconnected.
      }
    }
    if (wakeStream) {
      wakeStream.getTracks().forEach((track) => track.stop());
    }
    if (wakeContext) {
      const context = wakeContext;
      wakeContext = null;
      try {
        Promise.resolve(context.close()).catch(() => {});
      } catch (error) {
        // The context may already be closed.
      }
    }
    const session = wakeSession;
    wakeSession = "";
    if (session) {
      fetch(LOCAL_WAKE_END, {
        method: "POST",
        headers: { "X-Offgrid-Wake": session },
      }).catch(() => {});
    }
    wakeActive = false;
    wakeStream = null;
    wakeSource = null;
    wakeProcessor = null;
    wakeMute = null;
    wakeBuffer = [];
    wakeBufferSamples = 0;
    wakeQueue = [];
    wakeSending = false;
    if (!active) releaseScreen();
    wakeButton.textContent = tr("Local wake");
    wakeButton.setAttribute("aria-pressed", "false");
    wakeButton.disabled = !canLocalWake;
    if (!quiet) {
      if (localSession()) setStatus("Local talk ready");
      else if (active) setStatus("Listening for “Hey OffGrid”");
      else setStatus("off");
    }
  }

  async function startLocalWake() {
    if (wakeActive || wakeStarting) return;
    if (!canLocalWake) {
      showError(tr("Local wake needs microphone access and the Web Audio API."));
      return;
    }
    if (localBusy()) {
      showError(tr("Stop the local recording before you start local wake."));
      return;
    }
    if (active) stopVoice();
    showError("");
    wakeButton.disabled = true;
    wakeButton.textContent = tr("Starting…");
    const token = ++wakeStartToken;
    wakeStarting = true;
    try {
      // Create and resume the context before the first await so Chrome keeps
      // the click's user activation even when the wake model loads slowly.
      wakeContext = new AudioContextClass();
      if (wakeContext.resume) {
        try {
          Promise.resolve(wakeContext.resume()).catch(() => {});
        } catch (error) {
          // A later resume attempt may still succeed.
        }
      }
      let response = await fetch(LOCAL_WAKE_HEALTH);
      if (token !== wakeStartToken) return;
      let health = {};
      try {
        health = await response.json();
      } catch (error) {
        // The status below reports a non-JSON failure.
      }
      const wake = health.wake || {};
      if (!response.ok || !health.ok || !wake.ok) {
        throw new Error(
          (!health.ok ? health.detail : "") ||
            wake.detail ||
            "the local speech or wake-word model is not configured"
        );
      }
      response = await fetch(LOCAL_WAKE_START, { method: "POST" });
      let start = {};
      try {
        start = await response.json();
      } catch (error) {
        // The status below reports a non-JSON failure.
      }
      if (!response.ok || !start.id) {
        throw new Error(start.detail || start.error || "the helper did not start a wake session");
      }
      if (token !== wakeStartToken) {
        fetch(LOCAL_WAKE_END, {
          method: "POST",
          headers: { "X-Offgrid-Wake": start.id },
        }).catch(() => {});
        return;
      }
      wakeSession = start.id;
      if (wakeContext.state === "suspended" && wakeContext.resume) {
        wakeContext.resume().catch(() => {});
      }
      if (typeof wakeContext.createScriptProcessor !== "function") {
        throw new Error("this browser cannot process live audio");
      }
      wakeStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          sampleRate: 16000,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      if (token !== wakeStartToken || wakeContext.state === "closed") {
        wakeStream.getTracks().forEach((track) => track.stop());
        wakeStream = null;
        return;
      }
      wakeSource = wakeContext.createMediaStreamSource(wakeStream);
      wakeProcessor = wakeContext.createScriptProcessor(4096, 1, 1);
      wakeMute = wakeContext.createGain();
      wakeMute.gain.value = 0;
      wakeSource.connect(wakeProcessor);
      wakeProcessor.connect(wakeMute);
      wakeMute.connect(wakeContext.destination);
      wakeProcessor.onaudioprocess = handleWakeAudio;
      wakeActive = true;
      wakeStarting = false;
      wakeBuffer = [];
      wakeBufferSamples = 0;
      wakeQueue = [];
      wakeSending = false;
      holdScreen();
      wakeButton.textContent = tr("Stop wake");
      wakeButton.setAttribute("aria-pressed", "true");
      wakeButton.disabled = false;
      setStatus("Listening locally for “Hey OffGrid”…");
    } catch (error) {
      if (token !== wakeStartToken) return;
      stopLocalWake(true);
      setStatus("off");
      showError(
        "Local wake failed: " +
          (error && error.message ? error.message : error) +
          ". Run sh scripts/termux_voice_setup.sh --install --wake-model, then start the helper."
      );
    } finally {
      if (token === wakeStartToken) wakeStarting = false;
    }
  }

  async function finishLocalTalk() {
    const talk = localTalk;
    if (!talk) return;
    talk.busy = false;
    if (talk.stream) talk.stream.getTracks().forEach((track) => track.stop());
    talk.stream = null;
    talk.recorder = null;
    localButton.textContent = tr("Local talk");
    localButton.disabled = !active || paused;
    localButton.setAttribute("aria-pressed", "false");
    const chunks = talk.chunks;
    talk.chunks = [];
    if (!talk.session) localTalk = null;
    if (!chunks.length) {
      showError(tr("Local talk recorded no audio. Tap Local talk and speak, then tap Stop and send."));
      resumeAfterResponse();
      return;
    }
    localButton.disabled = true;
    setStatus("Transcribing locally…");
    try {
      const wav = await toWav(new Blob(chunks, { type: chunks[0].type || "audio/webm" }));
      const response = await fetch(LOCAL_STT_URL, {
        method: "POST",
        headers: { "Content-Type": "audio/wav" },
        body: wav,
      });
      let payload = {};
      try {
        payload = await response.json();
      } catch (error) {
        // The status below explains a non-JSON failure.
      }
      if (!response.ok) {
        throw new Error(payload.detail || payload.error || "the helper returned " + response.status);
      }
      if (!active) return;
      const text = String(payload.text || "").trim();
      if (!text) throw new Error("the helper heard no speech");
      submitCommand(text);
    } catch (error) {
      if (!active) return;
      showError(
        "Local voice failed: " +
          (error && error.message ? error.message : error) +
          ". Start the helper with sh scripts/termux_voice.sh."
      );
      resumeAfterResponse();
    } finally {
      localButton.disabled = !active || paused;
    }
  }

  function failLocalTalk(talk, message) {
    if (talk.stream) {
      talk.stream.getTracks().forEach((track) => track.stop());
      talk.stream = null;
    }
    if (localTalk === talk) localTalk = null;
    paused = false;
    if (talk.session) stopVoice();
    else resumeAfterResponse();
    showError(message);
  }

  async function startLocalTalk() {
    if (localBusy()) return;
    if (wakeActive || wakeStarting) stopLocalWake(true);
    if (active && (paused || speaking || awaitingCommand)) return;
    if (!canLocalTalk) {
      showError(tr("Local talk needs microphone access and a browser with MediaRecorder."));
      return;
    }
    showError("");
    const session = !active || localSession();
    if (!active) {
      active = true;
      paused = false;
      speaking = false;
      awaitingCommand = false;
      speechToken += 1;
      startButton.disabled = true;
      startButton.textContent = tr("Local talk only");
      stopButton.removeAttribute("hidden");
      button.setAttribute("aria-pressed", "true");
      button.title = tr("Local talk is on");
      setStatus("Local talk ready");
      holdScreen();
    } else if (!localSession()) {
      paused = true;
      abortRecognition();
    }
    const talk = { session, busy: true, stream: null, recorder: null, chunks: [] };
    localTalk = talk;
    localButton.disabled = true;
    try {
      talk.stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          sampleRate: 16000,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
    } catch (error) {
      failLocalTalk(talk, "Microphone access is blocked. Allow it for this page and try again.");
      return;
    }
    if (localTalk !== talk) {
      talk.stream.getTracks().forEach((track) => track.stop());
      return;
    }
    const options = {};
    for (const type of ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus"]) {
      if (!window.MediaRecorder.isTypeSupported || window.MediaRecorder.isTypeSupported(type)) {
        options.mimeType = type;
        break;
      }
    }
    try {
      talk.recorder = new MediaRecorder(talk.stream, options);
    } catch (error) {
      failLocalTalk(talk, "This browser cannot record audio for the local helper.");
      return;
    }
    talk.recorder.ondataavailable = (event) => {
      if (event.data && event.data.size) talk.chunks.push(event.data);
    };
    talk.recorder.onstop = () => {
      finishLocalTalk();
    };
    talk.recorder.start();
    localButton.textContent = tr("Stop and send");
    localButton.setAttribute("aria-pressed", "true");
    localButton.disabled = false;
    startButton.disabled = true;
    setStatus("Recording locally…");
  }

  function startVoice() {
    if (active || localBusy()) return;
    if (wakeActive || wakeStarting) stopLocalWake(true);
    if (!speechSupported) {
      showError(tr("This browser does not offer speech recognition. Use the text chat, or open Studio in Chrome on Android with a speech service."));
      setStatus("unavailable");
      return;
    }
    showError("");
    active = true;
    paused = false;
    speaking = false;
    awaitingCommand = false;
    speechToken += 1;
    startButton.disabled = true;
    startButton.textContent = tr("Listening…");
    localButton.disabled = !canLocalTalk;
    stopButton.removeAttribute("hidden");
    button.setAttribute("aria-pressed", "true");
    button.title = tr("Voice chat is on");
    setStatus("starting");
    holdScreen();
    if (!recognition) recognition = createRecognition();
    if (!recognition) {
      stopVoice();
      showError(tr("Voice could not start. Check the microphone permission and try again."));
      setStatus("mic off");
      return;
    }
    startRecognition();
  }

  function stopVoice() {
    if (wakeActive || wakeStarting) stopLocalWake(true);
    if (!active) return;
    active = false;
    paused = false;
    speaking = false;
    awaitingCommand = false;
    recognitionActive = false;
    speechToken += 1;
    window.clearTimeout(restartTimer);
    restartTimer = 0;
    window.clearTimeout(responseTimer);
    responseTimer = 0;
    abortRecognition();
    if (localTalk) {
      const talk = localTalk;
      localTalk = null;
      if (talk.recorder) {
        talk.recorder.onstop = null;
        try {
          talk.recorder.stop();
        } catch (error) {
          // It may already be inactive.
        }
      }
      if (talk.stream) talk.stream.getTracks().forEach((track) => track.stop());
    }
    localButton.textContent = tr("Local talk");
    localButton.setAttribute("aria-pressed", "false");
    localButton.disabled = !canLocalTalk;
    stopLocalAudio();
    if (synthSupported) window.speechSynthesis.cancel();
    releaseScreen();
    button.setAttribute("aria-pressed", "false");
    button.title = tr("Voice chat: say “Hey OffGrid”");
    startButton.disabled = !speechSupported;
    startButton.textContent = tr("Start listening");
    stopButton.setAttribute("hidden", "");
    setStatus("off");
    showError("");
  }

  startButton.addEventListener("click", startVoice);
  stopButton.addEventListener("click", stopVoice);
  localButton.addEventListener("click", () => {
    if (localBusy()) stopLocalTalk();
    else startLocalTalk();
  });
  wakeButton.addEventListener("click", () => {
    if (wakeActive || wakeStarting) stopLocalWake();
    else startLocalWake();
  });

  speakCheck.addEventListener("change", () => {
    speakChoiceTouched = true;
    speakReplies = Boolean(speakCheck.checked);
    if (!speakReplies && speaking) {
      speechToken += 1;
      speaking = false;
      stopLocalAudio();
      if (synthSupported) window.speechSynthesis.cancel();
      resumeAfterResponse();
    }
  });

  window.addEventListener("pagehide", () => {
    if (wakeActive || wakeStarting) stopLocalWake(true);
    if (active) stopVoice();
  });

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      if (wakeActive || wakeStarting) stopLocalWake(true);
      if (active) stopVoice();
    } else if (active) {
      holdScreen();
    }
  });

  if (typeof window.fetch === "function") {
    const nativeFetch = window.fetch.bind(window);
    window.fetch = function (input, init) {
      const request = nativeFetch(input, init);
      let capture = false;
      try {
        const url = typeof input === "string" ? input : (input && input.url) || "";
        if (active && CHAT_ENDPOINT.test(url)) {
          capture = true;
          if (init && typeof init.body === "string") {
            try {
              const body = JSON.parse(init.body);
              if (body && body.stream === false && (body.n_predict === 0 || body.n_predict === "0")) {
                capture = false;
              }
            } catch (error) {
              // A non-JSON body is still a chat request; capture the response.
            }
          }
        }
      } catch (error) {
        capture = false;
      }
      if (!capture) return request;
      return request.then(
        (response) => {
          if (response.ok) {
            try {
              captureAssistant(response.clone()).catch(() => resumeAfterResponse());
            } catch (error) {
              resumeAfterResponse();
            }
          } else {
            resumeAfterResponse();
          }
          return response;
        },
        (error) => {
          resumeAfterResponse();
          throw error;
        }
      );
    };
  }

  setStatus("off");
  localButton.disabled = !canLocalTalk;
  wakeButton.disabled = !canLocalWake;
  if (!speechSupported) {
    startButton.disabled = true;
    setStatus(canLocalTalk ? "local only" : "unavailable");
    setNote(
      canLocalTalk
        ? "This browser does not offer speech recognition. Local talk and the text chat still work."
        : "This browser does not offer speech recognition. Use the text chat, or open Studio in Chrome on Android with a speech service."
    );
  }
  if (!synthSupported) {
    speakReplies = false;
    speakCheck.checked = false;
    speakCheck.disabled = true;
    if (speechSupported) {
      setNote("Spoken replies need local reply speech on this browser. Voice input still works, and the reply stays in the chat.");
    }
  }
  if (typeof window.fetch === "function") {
    refreshLocalTts().catch(() => {});
  }
})();
