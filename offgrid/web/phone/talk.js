/* OffGrid phone hub: talk with the hosted drone agent, with dictation and read-aloud. */
"use strict";

(() => {
  const byId = (id) => document.getElementById(id);
  let hub = null;
  let busy = false;
  let recognition = null;
  let listening = false;

  const setError = (message) => {
    const node = byId("talk-error");
    if (!node) return;
    if (message) {
      node.textContent = String(message);
      node.hidden = false;
    } else {
      node.textContent = "";
      node.hidden = true;
    }
  };

  const setStatus = (message) => {
    const node = byId("talk-status");
    if (node) node.textContent = message ? String(message) : "";
  };

  const api = async (path, options) => {
    const settings = options || {};
    const init = {
      method: settings.method || (settings.body !== undefined ? "POST" : "GET"),
      headers: { Accept: "application/json" },
      credentials: "same-origin",
      cache: "no-store"
    };
    if (settings.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(settings.body);
    }
    const response = await fetch(path, init);
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    if (!response.ok) {
      const detail = data && data.error && data.error.message ? String(data.error.message) : "";
      const failure = new Error(detail || "The hub request failed.");
      failure.status = response.status;
      throw failure;
    }
    return data || {};
  };

  const renderPersona = () => {
    const stateNode = byId("persona-state");
    const nameNode = byId("persona-name");
    const roleNode = byId("persona-role");
    const metaNode = byId("persona-meta");
    const occupied = Boolean(hub && hub.occupied && hub.agent && hub.agent.name);
    if (!occupied) {
      if (stateNode) stateNode.textContent = "No agent";
      if (nameNode) nameNode.textContent = "No agent is hosted on the phone hub yet.";
      if (roleNode) roleNode.hidden = true;
      if (metaNode) {
        metaNode.hidden = false;
        metaNode.textContent = "Open OffGrid Studio, choose a drone with an agent, and host it on the phone hub.";
      }
      return;
    }
    const agent = hub.agent;
    if (stateNode) stateNode.textContent = "Hosted";
    if (nameNode) nameNode.textContent = String(agent.name || "Agent");
    if (roleNode) {
      const role = String(agent.role || "").trim();
      roleNode.hidden = !role;
      roleNode.textContent = role;
    }
    if (metaNode) {
      const bits = [];
      if (agent.style) bits.push("style " + String(agent.style));
      if (Array.isArray(agent.traits) && agent.traits.length) bits.push(String(agent.traits.join(", ")));
      bits.push(String(Number(hub.memory_count) || 0) + " memory note(s)");
      const home = String(hub.source_drone_name || hub.source_drone_id || "").trim();
      if (home) bits.push(hub.source_present ? "home drone " + home : "from " + home + " (offline)");
      metaNode.hidden = false;
      metaNode.textContent = bits.join(" · ");
    }
  };

  const scrollTranscript = () => {
    const box = byId("talk-transcript");
    if (box) box.scrollTop = box.scrollHeight;
  };

  const appendEntry = (role, name, text) => {
    const box = byId("talk-transcript");
    if (!box) return;
    const empty = byId("talk-empty");
    if (empty) empty.remove();
    const entry = document.createElement("article");
    entry.className = "entry " + (role === "you" ? "you" : "agent");
    const who = document.createElement("strong");
    who.textContent = name;
    const line = document.createElement("p");
    line.textContent = text;
    entry.appendChild(who);
    entry.appendChild(line);
    box.appendChild(entry);
    scrollTranscript();
  };

  const resetTranscript = () => {
    const box = byId("talk-transcript");
    if (!box) return;
    while (box.firstChild) box.removeChild(box.firstChild);
    const empty = document.createElement("p");
    empty.className = "hint";
    empty.id = "talk-empty";
    empty.textContent = "No messages yet. Type a message or tap Dictate.";
    box.appendChild(empty);
  };

  const canSpeak = () =>
    typeof window.speechSynthesis !== "undefined" &&
    typeof window.SpeechSynthesisUtterance !== "undefined";

  const stopReading = () => {
    if (canSpeak()) {
      try {
        window.speechSynthesis.cancel();
      } catch (error) {
        /* nothing to stop */
      }
    }
    const stopButton = byId("talk-stop-reading");
    if (stopButton) stopButton.hidden = true;
  };

  const readAloud = (text) => {
    const toggle = byId("talk-read-aloud");
    if (!toggle || !toggle.checked || !text) return;
    if (!canSpeak()) {
      setStatus("Read-aloud is not available in this browser.");
      return;
    }
    const stopButton = byId("talk-stop-reading");
    try {
      window.speechSynthesis.cancel();
      const line = new window.SpeechSynthesisUtterance(String(text));
      line.lang = document.documentElement.lang || "en";
      line.onstart = () => {
        if (stopButton) stopButton.hidden = false;
        setStatus("Reading the reply aloud…");
      };
      const done = () => {
        if (stopButton) stopButton.hidden = true;
        setStatus("");
      };
      line.onend = done;
      line.onerror = () => {
        done();
        setStatus("The reply could not be read aloud.");
      };
      window.speechSynthesis.speak(line);
    } catch (error) {
      if (stopButton) stopButton.hidden = true;
      setStatus("The reply could not be read aloud.");
    }
  };

  const setListening = (value) => {
    listening = Boolean(value);
    const button = byId("talk-dictate");
    if (!button) return;
    button.setAttribute("aria-pressed", listening ? "true" : "false");
    button.textContent = listening ? "Stop dictation" : "Dictate";
    if (listening) setStatus("Listening… speak your message.");
  };

  const toggleDictation = () => {
    if (listening && recognition) {
      try {
        recognition.stop();
      } catch (error) {
        setListening(false);
      }
      setListening(false);
      return;
    }
    const SpeechCtor = window.SpeechRecognition || window.webkitSpeechRecognition || null;
    if (!SpeechCtor) {
      setStatus("This browser has no dictation. Type your message, or use your keyboard's dictation key.");
      return;
    }
    const input = byId("talk-message");
    const base = input ? String(input.value || "").trim() : "";
    try {
      recognition = new SpeechCtor();
      recognition.lang = document.documentElement.lang || "en-US";
      recognition.interimResults = true;
      recognition.continuous = false;
      recognition.onstart = () => setListening(true);
      recognition.onresult = (event) => {
        let heard = "";
        const results = event && event.results ? event.results : [];
        for (let index = 0; index < results.length; index += 1) {
          heard += String(results[index][0].transcript || "");
        }
        if (input) {
          const combined = (base ? base + " " : "") + heard.trim();
          input.value = combined.slice(0, 240);
        }
        const last = results.length ? results[results.length - 1] : null;
        if (last && last.isFinal) setStatus("Dictation ready. Tap Send.");
      };
      recognition.onerror = (event) => {
        const reason = event && event.error ? String(event.error) : "unknown";
        setListening(false);
        setStatus(
          reason === "not-allowed" || reason === "service-not-allowed"
            ? "Microphone access was blocked. Allow the microphone or type your message."
            : "Dictation stopped (" + reason + "). Type your message instead."
        );
      };
      recognition.onend = () => setListening(false);
      recognition.start();
    } catch (error) {
      setListening(false);
      setStatus("Dictation could not start. Type your message instead.");
    }
  };

  const loadHub = async () => {
    try {
      hub = await api("/phone/api/hub");
      renderPersona();
    } catch (error) {
      setError(error && error.message ? error.message : "The hub agent could not load.");
      const stateNode = byId("persona-state");
      if (stateNode) stateNode.textContent = "Unavailable";
    }
  };

  const sendMessage = async (event) => {
    event.preventDefault();
    if (busy) return;
    setError("");
    const input = byId("talk-message");
    const button = byId("talk-send");
    const message = input ? String(input.value || "").trim() : "";
    if (!message) {
      setError("Type a message first, or tap Dictate.");
      return;
    }
    if (!hub || !hub.occupied || !hub.agent) {
      setError("No agent is hosted on the phone hub yet. Host a drone agent in OffGrid Studio first.");
      return;
    }
    const agentName = String(hub.agent.name || "Agent");
    appendEntry("you", "You", message);
    if (input) input.value = "";
    busy = true;
    if (button) {
      button.disabled = true;
      button.textContent = "Talking…";
    }
    setStatus("The hub agent is thinking…");
    try {
      const data = await api("/phone/api/talk", { method: "POST", body: { message: message.slice(0, 240) } });
      const reply = String((data && data.reply) || "");
      appendEntry("agent", agentName, reply);
      setStatus(data && data.reason ? String(data.reason) : "");
      readAloud(reply);
    } catch (error) {
      setError(error && error.message ? error.message : "The hub agent could not answer.");
      setStatus("");
    } finally {
      busy = false;
      if (button) {
        button.disabled = false;
        button.textContent = "Send";
      }
    }
  };

  const bind = () => {
    const form = byId("talk-form");
    if (form) form.addEventListener("submit", sendMessage);
    const dictate = byId("talk-dictate");
    if (dictate) dictate.addEventListener("click", toggleDictation);
    const clear = byId("talk-clear");
    if (clear) {
      clear.addEventListener("click", () => {
        setError("");
        setStatus("");
        stopReading();
        resetTranscript();
      });
    }
    const stop = byId("talk-stop-reading");
    if (stop) stop.addEventListener("click", stopReading);
    window.addEventListener("pagehide", stopReading);
  };

  document.addEventListener("DOMContentLoaded", () => {
    bind();
    loadHub();
  });
})();
