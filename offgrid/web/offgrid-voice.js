/* OffGrid Studio: hands-free voice chat with a wake word, independent of the chat bundle. */
(() => {
  "use strict";

  const badge = document.getElementById("offgrid-badge");
  const actions = badge && badge.querySelector(".offgrid-actions");
  if (!badge || !actions) return;

  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const speechSupported = Boolean(SpeechRecognition);
  const synthSupported = Boolean(window.speechSynthesis && window.SpeechSynthesisUtterance);
  const WAKE_PATTERN = /\bhey[\s,]+(?:off[\s-]*grid|studio|hub)\b[\s,.;:!?…-]*/i;
  const CHAT_ENDPOINT = /\/v1\/chat\/completions(?:[?#]|$)/;

  const button = document.createElement("button");
  button.id = "offgrid-voice-toggle";
  button.type = "button";
  button.textContent = "Voice";
  button.title = "Voice chat: say “Hey OffGrid”";
  button.setAttribute("aria-controls", "offgrid-voice");
  button.setAttribute("aria-expanded", "false");
  button.setAttribute("aria-pressed", "false");
  const logout = document.getElementById("offgrid-logout");
  actions.insertBefore(button, logout || null);

  const panel = document.createElement("div");
  panel.id = "offgrid-voice";
  panel.hidden = true;
  panel.innerHTML =
    '<div class="offgrid-voice-head"><strong>Voice chat</strong>' +
    '<span id="offgrid-voice-status" role="status" aria-live="polite">off</span></div>' +
    '<p class="offgrid-voice-lede">Tap <b>Start listening</b>, then say <b>“Hey OffGrid”</b> or ' +
    '<b>“Hey Studio”</b> and your message. The reply is read aloud.</p>' +
    '<div class="offgrid-voice-actions">' +
    '<button id="offgrid-voice-start" type="button">Start listening</button>' +
    '<button id="offgrid-voice-stop" type="button" hidden>Stop</button>' +
    "</div>" +
    '<label class="offgrid-voice-check"><input id="offgrid-voice-speak" type="checkbox" checked> Speak replies</label>' +
    '<p id="offgrid-voice-note" class="offgrid-voice-note">Voice uses this browser\'s speech service. ' +
    "It may need a network connection. Text chat stays available.</p>" +
    '<p id="offgrid-voice-error" class="offgrid-voice-error" role="alert" hidden></p>';
  badge.appendChild(panel);

  const status = document.getElementById("offgrid-voice-status");
  const startButton = document.getElementById("offgrid-voice-start");
  const stopButton = document.getElementById("offgrid-voice-stop");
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

  const setStatus = (value) => {
    if (status && status.textContent !== value) status.textContent = value;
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

  const otherToggles = [
    "offgrid-team-toggle",
    "offgrid-models-toggle",
    "offgrid-home-toggle",
    "offgrid-training-toggle",
    "offgrid-phone-toggle",
  ];
  const otherPanels = [
    "offgrid-team",
    "offgrid-models",
    "offgrid-home",
    "offgrid-training",
    "offgrid-phone",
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
    if (!active || wakeLock || !("wakeLock" in navigator)) return;
    let lock = null;
    try {
      lock = await navigator.wakeLock.request("screen");
    } catch (error) {
      return;
    }
    if (!active) {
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
    setStatus("Listening for “Hey OffGrid”");
    if (!recognitionActive) scheduleRestart();
  }

  function submitCommand(value) {
    const message = String(value || "").trim();
    if (!message) return;
    awaitingCommand = false;
    const composer = findComposer();
    if (!composer) {
      showError("I could not find the chat box. Open the chat and try again.");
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
        showError("I could not send that. Tap the send button, or type it in the chat.");
        resumeAfterResponse();
        return;
      }
      setStatus("Thinking…");
      window.clearTimeout(responseTimer);
      responseTimer = window.setTimeout(() => {
        if (active && paused) {
          showError("The reply is taking a while. Listening again.");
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

  function speakReply(value) {
    if (!active) return;
    const readable = cleanForSpeech(value);
    if (!speakReplies || !readable || !synthSupported) {
      resumeAfterResponse();
      return;
    }
    paused = true;
    speaking = true;
    abortRecognition();
    const token = ++speechToken;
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
      showError("Voice could not start. Check the microphone permission and try again.");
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

  function startVoice() {
    if (active) return;
    if (!speechSupported) {
      showError("This browser does not offer speech recognition. Use the text chat, or open Studio in Chrome on Android with a speech service.");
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
    startButton.textContent = "Listening…";
    stopButton.removeAttribute("hidden");
    button.setAttribute("aria-pressed", "true");
    button.title = "Voice chat is on";
    setStatus("starting");
    holdScreen();
    if (!recognition) recognition = createRecognition();
    if (!recognition) {
      stopVoice();
      showError("Voice could not start. Check the microphone permission and try again.");
      setStatus("mic off");
      return;
    }
    startRecognition();
  }

  function stopVoice() {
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
    if (synthSupported) window.speechSynthesis.cancel();
    releaseScreen();
    button.setAttribute("aria-pressed", "false");
    button.title = "Voice chat: say “Hey OffGrid”";
    startButton.disabled = !speechSupported;
    startButton.textContent = "Start listening";
    stopButton.setAttribute("hidden", "");
    setStatus("off");
    showError("");
  }

  startButton.addEventListener("click", startVoice);
  stopButton.addEventListener("click", stopVoice);

  speakCheck.addEventListener("change", () => {
    speakReplies = Boolean(speakCheck.checked);
    if (!speakReplies && speaking) {
      speechToken += 1;
      speaking = false;
      window.speechSynthesis.cancel();
      resumeAfterResponse();
    }
  });

  window.addEventListener("pagehide", () => {
    if (active) stopVoice();
  });

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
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
  if (!speechSupported) {
    startButton.disabled = true;
    setStatus("unavailable");
    setNote(
      "This browser does not offer speech recognition. Use the text chat, or open Studio in Chrome on Android with a speech service."
    );
  }
  if (!synthSupported) {
    speakReplies = false;
    speakCheck.checked = false;
    speakCheck.disabled = true;
    if (speechSupported) {
      setNote("Spoken replies are not available in this browser. Voice input still works, and the reply stays in the chat.");
    }
  }
})();
