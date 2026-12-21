/* OffGrid Command Center: field mode. */
"use strict";

  /* ---------------------------------------------------------------- */
  /* Field mode                                                      */
  /* ---------------------------------------------------------------- */

  const fieldStopAudio = () => {
    state.fieldAudioToken = Number(state.fieldAudioToken || 0) + 1;
    state.fieldSpeechToken = Number(state.fieldSpeechToken || 0) + 1;
    if (state.fieldAudio) {
      try { state.fieldAudio.pause(); } catch (ignored) { /* audio may already be closed */ }
      state.fieldAudio = null;
    }
    if (state.fieldAudioUrl) {
      try { URL.revokeObjectURL(state.fieldAudioUrl); } catch (ignored) { /* ignore */ }
      state.fieldAudioUrl = "";
    }
  };

  const decodeAudioBytes = (encoded) => {
    const binary = window.atob(String(encoded || ""));
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) {
      bytes[index] = binary.charCodeAt(index);
    }
    return bytes;
  };

  const playFieldAudio = (base64, mime, onDone) => {
    fieldStopAudio();
    const token = Number(state.fieldAudioToken || 0);
    const finish = (reason) => {
      if (typeof onDone === "function") onDone(reason);
    };
    const bytes = decodeAudioBytes(base64);
    const blob = new Blob([bytes], { type: String(mime || "audio/wav") });
    const url = URL.createObjectURL(blob);
    state.fieldAudioUrl = url;
    const audio = new Audio(url);
    audio.playbackRate = Number(state.fieldAudioRate) || 1;
    state.fieldAudio = audio;
    const cleanup = () => {
      if (state.fieldAudio === audio) state.fieldAudio = null;
      if (state.fieldAudioUrl === url) {
        try { URL.revokeObjectURL(url); } catch (ignored) { /* ignore */ }
        state.fieldAudioUrl = "";
      }
    };
    audio.addEventListener("ended", () => {
      cleanup();
      if (token === Number(state.fieldAudioToken || 0)) {
        setText("field-speech-note", "Finished reading.");
        finish("ended");
      }
    });
    audio.addEventListener("error", () => {
      cleanup();
      if (token === Number(state.fieldAudioToken || 0)) {
        setText("field-speech-note", "The local audio could not play. The card text is shown above.");
        finish("error");
      }
    });
    const played = audio.play();
    if (played && typeof played.catch === "function") {
      played.catch(() => {
        cleanup();
        if (token === Number(state.fieldAudioToken || 0)) {
          setText("field-speech-note", "Audio is ready, but the browser blocked automatic playback. Press Read aloud again.");
          finish("error");
        }
      });
    }
  };

  const playFieldAudioSegments = (segments, onDone) => {
    const finish = (reason) => {
      if (typeof onDone === "function") onDone(reason);
    };
    const playable = (Array.isArray(segments) ? segments : []).filter((segment) => segment && segment.audio_base64);
    if (!playable.length) {
      setText("field-speech-note", "Local speech returned no audio. The text is shown above.");
      finish("error");
      return;
    }
    fieldStopAudio();
    const token = Number(state.fieldAudioToken || 0);
    const playAt = (index) => {
      if (token !== Number(state.fieldAudioToken || 0)) return;
      if (index >= playable.length) {
        setText("field-speech-note", "Finished reading.");
        finish("ended");
        return;
      }
      const segment = playable[index];
      let bytes;
      try {
        bytes = decodeAudioBytes(String(segment.audio_base64 || ""));
      } catch (error) {
        if (token === Number(state.fieldAudioToken || 0)) {
          setText("field-speech-note", "The local audio could not be decoded. The text is shown above.");
          finish("error");
        }
        return;
      }
      const blob = new Blob([bytes], { type: String(segment.mime || "audio/wav") });
      const url = URL.createObjectURL(blob);
      state.fieldAudioUrl = url;
      const audio = new Audio(url);
      audio.playbackRate = Number(state.fieldAudioRate) || 1;
      state.fieldAudio = audio;
      let finished = false;
      const cleanup = () => {
        if (state.fieldAudio === audio) state.fieldAudio = null;
        if (state.fieldAudioUrl === url) {
          try { URL.revokeObjectURL(url); } catch (ignored) { /* ignore */ }
          state.fieldAudioUrl = "";
        }
      };
      const next = () => {
        if (finished) return;
        finished = true;
        cleanup();
        if (token === Number(state.fieldAudioToken || 0)) playAt(index + 1);
      };
      audio.addEventListener("ended", next);
      audio.addEventListener("error", () => {
        if (finished) return;
        finished = true;
        cleanup();
        if (token === Number(state.fieldAudioToken || 0)) {
          setText("field-speech-note", "The local audio could not play. The text is shown above.");
          finish("error");
        }
      });
      const played = audio.play();
      if (played && typeof played.catch === "function") {
        played.catch(() => {
          if (finished) return;
          finished = true;
          cleanup();
          if (token === Number(state.fieldAudioToken || 0)) {
            setText("field-speech-note", "Audio is ready, but the browser blocked automatic playback. Press Read aloud again.");
            finish("error");
          }
        });
      }
    };
    playAt(0);
  };

  const fieldPowerText = (power) => {
    if (!power || typeof power !== "object") return "";
    const parts = [];
    if (power.message) parts.push(String(power.message));
    if (Array.isArray(power.reasons) && power.reasons.length) parts.push(power.reasons.map(String).join("; "));
    if (!parts.length && power.reason) parts.push(String(power.reason));
    if (power.battery_percent !== undefined && power.battery_percent !== null) parts.push("Battery " + formatNumber(power.battery_percent, 0) + "%");
    if (power.temperature_c !== undefined && power.temperature_c !== null) parts.push("Temperature " + formatNumber(power.temperature_c, 0) + " C");
    return parts.join(" · ");
  };

  const openFieldLink = (link) => {
    if (!link || typeof link !== "object") return;
    const section = String(link.section || "");
    const target = String(link.target || "");
    if (section === "learn") {
      setActiveView("learn");
      syncHash("learn", true);
      focusViewTitle();
      Promise.resolve(loadLearning()).catch(() => {}).then(() => {
        if (target) startLesson(target);
      });
    } else if (section === "library") {
      setActiveView("library");
      syncHash("library", true);
      focusViewTitle();
      loadView("library").catch(() => {});
    } else {
      toast("Saved guide: " + (String(link.label || "Guide")) + (target ? " · " + target : ""), false);
    }
  };

  const renderFieldChecklists = (info) => {
    const container = byId("field-checklists");
    const guidesBox = byId("field-guides");
    const checklists = Array.isArray(info && info.checklists) ? info.checklists : [];
    const guideMap = new Map();
    if (container) {
      clearNode(container);
      if (!checklists.length) container.appendChild(make("p", { className: "empty-note", text: "No field checklists were returned." }));
      checklists.forEach((item) => {
        const links = Array.isArray(item.links) ? item.links : [];
        const actions = [];
        const checklistText = String(item.text || (Array.isArray(item.steps) ? item.steps.join(" ") : "")).trim();
        const checklistId = String(item.id || "");
        if (checklistText) {
          actions.push(make("button", {
            type: "button",
            className: "button small secondary",
            text: "Read steps",
            on: { click: () => {
              if (checklistId) {
                openFieldChecklist(checklistId, true).catch((error) => {
                  setError("field-error", friendlyApiError(error, "Local speech could not be prepared."));
                });
              } else {
                setError("field-error", "");
                setText("field-speech-note", "Preparing local speech…");
                requestFieldSpeech({ text: checklistText }, true).catch((error) => {
                  setError("field-error", friendlyApiError(error, "Local speech could not be prepared."));
                });
              }
            } }
          }));
        }
        links.forEach((link) => {
          actions.push(make("button", {
            type: "button",
            className: "button small secondary",
            text: String(link.label || "Open link"),
            on: { click: () => openFieldLink(link) }
          }));
        });
        const steps = Array.isArray(item.steps) ? item.steps : [];
        const stepCount = steps.length || Number(item.step_count || 0);
        const stopConditions = Array.isArray(item.stop_conditions) ? item.stop_conditions : [];
        const stepList = steps.length
          ? make("ol", { className: "field-checklist-steps" }, steps.map((step) => make("li", { text: String(step) })))
          : null;
        const stopNote = stopConditions.length
          ? make("p", { className: "muted small", text: "Stop if: " + stopConditions.map(String).join(" ") })
          : null;
        container.appendChild(
          make("div", {
            id: checklistId ? "field-checklist-" + checklistId : undefined,
            className: "list-item field-checklist-item",
            dataset: { checklistId },
            "aria-current": checklistId && state.fieldChecklistId === checklistId ? "true" : "false"
          }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(item.title || item.id || "Checklist") }),
              make("span", { className: "item-detail", text: [String(item.summary || "").trim(), stepCount ? stepCount + " checks" : ""].filter(Boolean).join(" · ") }),
              stepList,
              stopNote
            ]),
            actions.length ? make("div", { className: "item-actions" }, actions) : null
          ])
        );
        (Array.isArray(item.saved_guides) ? item.saved_guides : []).forEach((guide) => {
          const key = String(guide.target || guide.label || "") + "|" + String(guide.label || "");
          if (key && !guideMap.has(key)) guideMap.set(key, guide);
        });
      });
    }
    if (guidesBox) {
      clearNode(guidesBox);
      if (!guideMap.size) {
        guidesBox.appendChild(make("p", { className: "empty-note", text: "No saved guides found in this workspace." }));
      }
      guideMap.forEach((guide) => {
        guidesBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(guide.label || "Saved guide") }),
              make("span", { className: "item-detail", text: String(guide.target || "") })
            ])
          ])
        );
      });
    }
  };

  const fieldCardText = (card) => {
    if (!card || typeof card !== "object") return "";
    if (typeof card.text === "string" && card.text) return card.text;
    const lines = [];
    if (card.title) lines.push(String(card.title).toUpperCase(), "");
    if (card.intro) lines.push(String(card.intro), "");
    if (card.call_first) lines.push("CALL FIRST: " + String(card.call_first), "");
    if (Array.isArray(card.steps) && card.steps.length) {
      lines.push("Steps:");
      card.steps.forEach((step, index) => lines.push(String(index + 1) + ". " + String(step)));
      lines.push("");
    }
    if (Array.isArray(card.do_not) && card.do_not.length) {
      lines.push("Do not:");
      card.do_not.forEach((item) => lines.push("- " + String(item)));
      lines.push("");
    }
    if (card.disclaimer) lines.push(String(card.disclaimer));
    return lines.join("\n").trim();
  };

  const fieldChecklistText = (item) => {
    if (!item || typeof item !== "object") return "";
    if (typeof item.text === "string" && item.text) return item.text;
    const lines = [];
    if (item.title) lines.push(String(item.title).toUpperCase(), "");
    if (item.summary) lines.push(String(item.summary), "");
    if (Array.isArray(item.steps) && item.steps.length) {
      lines.push("Checks:");
      item.steps.forEach((step, index) => lines.push(String(index + 1) + ". " + String(step)));
      lines.push("");
    }
    if (Array.isArray(item.stop_conditions) && item.stop_conditions.length) {
      lines.push("Stop conditions:");
      item.stop_conditions.forEach((entry) => lines.push("- " + String(entry)));
    }
    return lines.join("\n").trim();
  };

  const fieldSequence = () => {
    const info = state.fieldMode || {};
    const cards = Array.isArray(info.cards) ? info.cards : [];
    const checklists = Array.isArray(info.checklists) ? info.checklists : [];
    const items = [];
    cards.forEach((card) => {
      const id = String(card.id || "");
      if (id) items.push({ kind: "card", id, title: String(card.title || id) });
    });
    checklists.forEach((item) => {
      const id = String(item.id || "");
      if (id) items.push({ kind: "checklist", id, title: String(item.title || id) });
    });
    return items;
  };

  const syncFieldSelectionControls = () => {
    document.querySelectorAll(".field-card-button").forEach((button) => {
      button.setAttribute("aria-pressed", !state.fieldChecklistId && button.dataset.cardId === state.fieldCardId ? "true" : "false");
    });
    document.querySelectorAll(".field-checklist-item").forEach((node) => {
      const selected = Boolean(state.fieldChecklistId) && node.dataset.checklistId === state.fieldChecklistId;
      node.setAttribute("aria-current", selected ? "true" : "false");
      node.classList.toggle("field-item-selected", selected);
    });
  };

  const showFieldDetail = (kind, item) => {
    const detail = byId("field-card-detail");
    if (!detail || !item) {
      if (detail) detail.hidden = true;
      return;
    }
    detail.hidden = false;
    setText("field-card-title", String(item.title || item.id || (kind === "checklist" ? "Checklist" : "Emergency card")));
    const intro = kind === "checklist"
      ? ["Checklist", String(item.summary || "")].filter(Boolean).join(" · ")
      : String(item.intro || "");
    setText("field-card-intro", intro);
    setText("field-card-text", kind === "checklist" ? fieldChecklistText(item) : fieldCardText(item));
  };

  const fieldPrintKey = (kind, id) => String(kind || "item") + ":" + String(id || "");

  const fieldPrintEntries = (info) => {
    const cards = Array.isArray(info && info.cards) ? info.cards : [];
    const checklists = Array.isArray(info && info.checklists) ? info.checklists : [];
    const entries = [];
    cards.forEach((card) => {
      const id = String(card.id || "");
      if (id) entries.push({ kind: "card", id, title: String(card.title || id), text: fieldCardText(card) });
    });
    checklists.forEach((item) => {
      const id = String(item.id || "");
      if (id) entries.push({ kind: "checklist", id, title: String(item.title || id), text: fieldChecklistText(item) });
    });
    return entries;
  };

  const renderFieldPrintOptions = (info) => {
    const box = byId("field-print-options");
    if (!box) return;
    clearNode(box);
    const entries = fieldPrintEntries(info);
    if (!entries.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No field cards or checklists to print." }));
      return;
    }
    const updatePrintNote = () => {
      const count = entries.filter((entry) => state.fieldPrintSelection[fieldPrintKey(entry.kind, entry.id)] !== false).length;
      setText("field-print-note", count + " of " + entries.length + " items selected for printing.");
    };
    entries.forEach((entry) => {
      const key = fieldPrintKey(entry.kind, entry.id);
      const checked = state.fieldPrintSelection[key] !== false;
      const boxInput = make("input", {
        type: "checkbox",
        checked,
        dataset: { printKey: key },
        on: {
          change: (event) => {
            const target = event && event.target ? event.target : boxInput;
            state.fieldPrintSelection[key] = Boolean(target.checked);
            renderFieldPrintArea();
            updatePrintNote();
          }
        }
      });
      box.appendChild(make("label", { className: "check-line" }, [
        boxInput,
        make("span", { text: (entry.kind === "card" ? "Card: " : "Checklist: ") + entry.title })
      ]));
    });
    updatePrintNote();
  };

  const renderFieldPrintArea = () => {
    const area = byId("field-print-area");
    if (!area) return false;
    clearNode(area);
    const info = state.fieldMode || {};
    const entries = fieldPrintEntries(info);
    const chosen = entries.filter((entry) => state.fieldPrintSelection[fieldPrintKey(entry.kind, entry.id)] !== false);
    if (!chosen.length) return false;
    chosen.forEach((entry) => {
      area.appendChild(make("article", { className: "print-item" }, [
        make("h2", { text: entry.title }),
        make("pre", { text: entry.text })
      ]));
    });
    const disclaimer = String(info.disclaimer || "Offline field guidance only. Call local emergency services first when needed.");
    area.appendChild(make("p", { className: "print-note", text: disclaimer + " Local offline copy. Voice commands and speech need no cloud account." }));
    return true;
  };

  const printSelectedField = () => {
    if (!renderFieldPrintArea()) {
      setText("field-print-note", "Choose at least one card or checklist to print.");
      return;
    }
    if (typeof window.print === "function") {
      try {
        window.print();
        return;
      } catch (ignored) { /* fall through */ }
    }
    setText("field-print-note", "The print dialog is not available in this browser. The selected text is ready in the print area.");
  };

  const packetInputs = (root) => {
    const found = [];
    const walk = (node) => {
      if (!node) return;
      if (String(node.tagName || "").toUpperCase() === "INPUT") found.push(node);
      const children = node.children || node.childNodes || [];
      for (let index = 0; index < children.length; index += 1) walk(children[index]);
    };
    walk(root);
    return found;
  };

  const collectFieldPacketSelection = () => {
    const cardsBox = byId("field-packet-options");
    const libraryBox = byId("field-packet-library-options");
    const inputs = packetInputs(cardsBox).concat(packetInputs(libraryBox));
    const cards = [];
    const checklists = [];
    const notePaths = [];
    const manualIds = [];
    inputs.forEach((input) => {
      if (!input.checked) return;
      const kind = String(input.dataset && input.dataset.packetKind || "");
      const id = String(input.dataset && input.dataset.packetId || "");
      if (!id) return;
      if (kind === "card") cards.push(id);
      else if (kind === "checklist") checklists.push(id);
      else if (kind === "note") notePaths.push(id);
      else if (kind === "manual") manualIds.push(id);
    });
    const linesNode = byId("field-packet-manual-lines");
    const rawLines = linesNode ? String(linesNode.value === undefined || linesNode.value === null ? "" : linesNode.value).trim() : "";
    const manualLinesValue = rawLines === "" ? 25 : Number(rawLines);
    const manualLines = Number.isFinite(manualLinesValue) ? Math.max(1, Math.min(80, Math.round(manualLinesValue))) : 25;
    const titleNode = byId("field-packet-title");
    const title = titleNode ? String(titleNode.value || "").trim() : "";
    return { cards, checklists, note_paths: notePaths, manual_ids: manualIds, manual_lines: manualLines, title };
  };

  const hasFieldPacketSelection = (selection) => Boolean(
    selection && ((selection.cards && selection.cards.length) || (selection.checklists && selection.checklists.length) || (selection.note_paths && selection.note_paths.length) || (selection.manual_ids && selection.manual_ids.length))
  );

  const renderFieldPacketOptions = (info, library) => {
    const cardsBox = byId("field-packet-options");
    const libraryBox = byId("field-packet-library-options");
    if (cardsBox) {
      clearNode(cardsBox);
      const entries = fieldPrintEntries(info);
      if (!entries.length) cardsBox.appendChild(make("p", { className: "empty-note", text: "No field cards or checklists are available." }));
      entries.forEach((entry) => {
        const label = (entry.kind === "card" ? "Card: " : "Checklist: ") + entry.title;
        cardsBox.appendChild(make("label", { className: "check-line" }, [
          make("input", { type: "checkbox", checked: true, dataset: { packetKind: entry.kind, packetId: entry.id } }),
          make("span", { text: label })
        ]));
      });
    }
    if (libraryBox) {
      clearNode(libraryBox);
      const data = library && typeof library === "object" ? library : {};
      const notes = Array.isArray(data.notes) ? data.notes : [];
      const manuals = Array.isArray(data.manuals) ? data.manuals : [];
      if (!notes.length && !manuals.length) {
        libraryBox.appendChild(make("p", { className: "empty-note", text: "Open this panel to load saved notes and manuals." }));
      }
      notes.forEach((note) => {
        const path = String(note.path || "");
        if (!path) return;
        libraryBox.appendChild(make("label", { className: "check-line" }, [
          make("input", { type: "checkbox", dataset: { packetKind: "note", packetId: path } }),
          make("span", { text: "Note: " + String(note.title || path) })
        ]));
      });
      manuals.forEach((manual) => {
        const id = String(manual.id || "");
        if (!id) return;
        libraryBox.appendChild(make("label", { className: "check-line" }, [
          make("input", { type: "checkbox", dataset: { packetKind: "manual", packetId: id } }),
          make("span", { text: "Manual: " + String(manual.title || id) })
        ]));
      });
    }
  };

  const loadFieldPacketLibrary = async () => {
    try {
      const data = await request("/api/library", { timeout: 60000 });
      state.fieldPacketLibrary = data && typeof data === "object" ? data : {};
      renderFieldPacketOptions(state.fieldMode || {}, state.fieldPacketLibrary);
      updateFieldPresetSummary();
      setError("field-packet-error", "");
      setText("field-packet-note", "Choose items, then build the packet.");
      return true;
    } catch (error) {
      state.fieldPacketLibrary = null;
      const libraryBox = byId("field-packet-library-options");
      if (libraryBox) {
        clearNode(libraryBox);
        libraryBox.appendChild(make("p", { className: "empty-note", text: "Saved notes and manuals could not load." }));
      }
      updateFieldPresetSummary();
      setError("field-packet-error", friendlyApiError(error, "Saved notes and manuals could not load."));
      return false;
    }
  };

  const renderFieldPresetOptions = (presets) => {
    const select = byId("field-preset-select");
    if (!select) return;
    const current = String(select.value || "");
    const list = Array.isArray(presets) ? presets : [];
    clearNode(select);
    select.appendChild(make("option", { value: "", text: list.length ? "Choose a saved preset" : "No saved presets" }));
    list.forEach((preset) => {
      if (!preset || typeof preset !== "object") return;
      const id = String(preset.id || "");
      if (!id) return;
      const privateTag = preset.private_items ? " (notes or manuals)" : "";
      select.appendChild(make("option", { value: id, text: String(preset.name || id) + privateTag }));
    });
    if (current && list.some((preset) => preset && String(preset.id) === current)) select.value = current;
    else select.value = "";
    const removeButton = byId("field-preset-delete");
    if (removeButton) removeButton.disabled = !list.length;
    updateFieldPresetSummary();
  };

  const loadFieldPresets = async () => {
    try {
      const data = await request("/api/field-mode/presets", { timeout: 30000 });
      const presets = data && Array.isArray(data.presets) ? data.presets : [];
      state.fieldPacketPresets = presets;
      renderFieldPresetOptions(presets);
      setError("field-preset-error", "");
      if (!presets.length) setText("field-preset-note", "No saved presets yet. Choose items, then save them with a name.");
    } catch (error) {
      state.fieldPacketPresets = null;
      renderFieldPresetOptions([]);
      setError("field-preset-error", friendlyApiError(error, "Saved presets could not load."));
    }
  };

  const resetFieldPacketCaches = () => {
    state.fieldPacketLibrary = null;
    state.fieldPacketPresets = null;
    state.fieldPacket = null;
    renderFieldPacketOptions(state.fieldMode || {}, null);
    renderFieldPresetOptions([]);
    renderFieldPacketPreview(null);
    const printArea = byId("field-print-area");
    if (printArea) clearNode(printArea);
    const printBtn = byId("field-packet-print");
    if (printBtn) printBtn.disabled = true;
    setFieldPacketDownloadButtons(null);
    const nameNode = byId("field-preset-name");
    if (nameNode) nameNode.value = "";
    setText("field-preset-note", "");
    setError("field-preset-error", "");
  };

  const selectedFieldPreset = () => {
    const select = byId("field-preset-select");
    const id = String(select && select.value || "");
    if (!id) return null;
    const presets = Array.isArray(state.fieldPacketPresets) ? state.fieldPacketPresets : [];
    return presets.find((preset) => preset && String(preset.id) === id) || null;
  };

  const unavailablePresetItems = (preset) => {
    const inputs = packetInputs(byId("field-packet-options")).concat(packetInputs(byId("field-packet-library-options")));
    const available = new Set();
    inputs.forEach((input) => {
      const kind = String(input.dataset && input.dataset.packetKind || "");
      const id = String(input.dataset && input.dataset.packetId || "");
      if (kind && id) available.add(kind + ":" + id);
    });
    const missing = new Set();
    [
      ["cards", "card", "card"],
      ["checklists", "checklist", "checklist"],
      ["note_paths", "note", "note"],
      ["manual_ids", "manual", "manual"]
    ].forEach(([key, kind, label]) => {
      (Array.isArray(preset[key]) ? preset[key] : []).forEach((raw) => {
        if (!available.has(kind + ":" + String(raw))) missing.add(label + " (" + String(raw) + ")");
      });
    });
    return Array.from(missing);
  };

  const updateFieldPresetSummary = () => {
    const summary = byId("field-preset-summary");
    if (!summary) return;
    const preset = selectedFieldPreset();
    if (!preset) {
      setText("field-preset-summary", "Choose a saved preset to see its item counts.");
      return;
    }
    const counts = [
      [Array.isArray(preset.cards) ? preset.cards.length : 0, "card"],
      [Array.isArray(preset.checklists) ? preset.checklists.length : 0, "checklist"],
      [Array.isArray(preset.note_paths) ? preset.note_paths.length : 0, "note"],
      [Array.isArray(preset.manual_ids) ? preset.manual_ids.length : 0, "manual"]
    ];
    const countText = counts.map(([count, label]) => String(count) + " " + label + (count === 1 ? "" : "s")).join(", ");
    const missing = unavailablePresetItems(preset);
    let line = "Preset items: " + countText + ".";
    if (missing.length) line += " Missing now: " + missing.join(", ") + ".";
    else line += " All items are available.";
    setText("field-preset-summary", line);
  };

  const applyFieldPresetSelection = (preset) => {
    const cards = new Set((Array.isArray(preset.cards) ? preset.cards : []).map(String));
    const checklists = new Set((Array.isArray(preset.checklists) ? preset.checklists : []).map(String));
    const notes = new Set((Array.isArray(preset.note_paths) ? preset.note_paths : []).map(String));
    const manuals = new Set((Array.isArray(preset.manual_ids) ? preset.manual_ids : []).map(String));
    const inputs = packetInputs(byId("field-packet-options")).concat(packetInputs(byId("field-packet-library-options")));
    inputs.forEach((input) => {
      const kind = String(input.dataset && input.dataset.packetKind || "");
      const id = String(input.dataset && input.dataset.packetId || "");
      if (!id) return;
      if (kind === "card") input.checked = cards.has(id);
      else if (kind === "checklist") input.checked = checklists.has(id);
      else if (kind === "note") input.checked = notes.has(id);
      else if (kind === "manual") input.checked = manuals.has(id);
    });
    const titleNode = byId("field-packet-title");
    if (titleNode) titleNode.value = String(preset.title || "");
    const linesNode = byId("field-packet-manual-lines");
    if (linesNode) linesNode.value = String(Number(preset.manual_lines) || 25);
  };

  const useFieldPreset = async () => {
    setError("field-preset-error", "");
    setText("field-preset-note", "");
    const preset = selectedFieldPreset();
    if (!preset) {
      setError("field-preset-error", "Choose a saved preset first.");
      return;
    }
    try {
      const libraryBox = byId("field-packet-library-options");
      const needsLibrary = (Array.isArray(preset.note_paths) && preset.note_paths.length) || (Array.isArray(preset.manual_ids) && preset.manual_ids.length);
      if (needsLibrary && libraryBox && !state.fieldPacketLibrary) {
        const loaded = await loadFieldPacketLibrary();
        if (!loaded || !state.fieldPacketLibrary) {
          setError("field-preset-error", "Saved notes and manuals could not load. Unlock or check the library, then use the preset again.");
          return;
        }
      }
      const missing = unavailablePresetItems(preset);
      if (missing.length) {
        setError("field-preset-error", "This preset needs items that are not available now: " + missing.join(", ") + ". Update the preset or restore the items.");
        return;
      }
      applyFieldPresetSelection(preset);
      setText("field-preset-note", "Preset loaded: " + String(preset.name || "saved preset") + ".");
      await buildFieldPacket();
    } catch (error) {
      setError("field-preset-error", friendlyApiError(error, "The saved preset could not be used."));
    }
  };

  const saveFieldPreset = async () => {
    setError("field-preset-error", "");
    setText("field-preset-note", "");
    const nameNode = byId("field-preset-name");
    const name = String(nameNode ? nameNode.value || "" : "").trim();
    if (!name) {
      setError("field-preset-error", "Enter a preset name first.");
      return;
    }
    const libraryBox = byId("field-packet-library-options");
    const libraryLoaded = libraryBox && !state.fieldPacketLibrary ? await loadFieldPacketLibrary() : true;
    const selected = selectedFieldPreset();
    if (selected) {
      const missing = unavailablePresetItems(selected);
      if (missing.length) {
        if (!libraryLoaded) {
          setError("field-preset-error", "Saved notes and manuals could not load. Unlock or check the library, then save the preset again.");
        } else {
          setError("field-preset-error", "This preset needs items that are not available now: " + missing.join(", ") + ". Update the preset or restore the items.");
        }
        return;
      }
    }
    const selection = collectFieldPacketSelection();
    if (!hasFieldPacketSelection(selection)) {
      setError("field-preset-error", "Choose at least one card, checklist, note or manual before saving.");
      return;
    }
    const body = {
      name,
      cards: selection.cards,
      checklists: selection.checklists,
      note_paths: selection.note_paths,
      manual_ids: selection.manual_ids,
      manual_lines: selection.manual_lines
    };
    if (selection.title) body.title = selection.title;
    if (selected) body.id = String(selected.id || "");
    const button = byId("field-preset-save");
    setBusy(button, true, "Saving…", "Save current choices");
    try {
      const data = await request("/api/field-mode/presets/save", { method: "POST", body, timeout: 30000 });
      const presets = data && Array.isArray(data.presets) ? data.presets : [];
      state.fieldPacketPresets = presets;
      renderFieldPresetOptions(presets);
      const saved = data && data.preset && typeof data.preset === "object" ? data.preset : null;
      const select = byId("field-preset-select");
      if (saved && select) select.value = String(saved.id || "");
      updateFieldPresetSummary();
      setText("field-preset-note", "Preset saved: " + String(saved && saved.name || name) + ".");
    } catch (error) {
      setText("field-preset-note", "");
      setError("field-preset-error", friendlyApiError(error, "The saved preset could not be saved."));
    } finally {
      setBusy(button, false, "Saving…", "Save current choices");
    }
  };

  const deleteFieldPreset = async () => {
    setError("field-preset-error", "");
    setText("field-preset-note", "");
    const preset = selectedFieldPreset();
    if (!preset) {
      setError("field-preset-error", "Choose a saved preset first.");
      return;
    }
    if (typeof window.confirm === "function" && !window.confirm("Delete saved field preset \"" + String(preset.name || "preset") + "\"?")) return;
    const button = byId("field-preset-delete");
    setBusy(button, true, "Deleting…", "Delete preset");
    try {
      const data = await request("/api/field-mode/presets/delete", { method: "POST", body: { id: String(preset.id || ""), confirm: true }, timeout: 30000 });
      const presets = data && Array.isArray(data.presets) ? data.presets : [];
      state.fieldPacketPresets = presets;
      renderFieldPresetOptions(presets);
      const nameNode = byId("field-preset-name");
      if (nameNode) nameNode.value = "";
      setText("field-preset-note", "Preset deleted: " + String(preset.name || "saved preset") + ".");
    } catch (error) {
      setText("field-preset-note", "");
      setError("field-preset-error", friendlyApiError(error, "The saved preset could not be deleted."));
    } finally {
      setBusy(button, false, "Deleting…", "Delete preset");
      if (button) button.disabled = !(Array.isArray(state.fieldPacketPresets) && state.fieldPacketPresets.length);
    }
  };

  const packetContentsItems = (packet, sections) => {
    const contents = packet && packet.contents && typeof packet.contents === "object" ? packet.contents : null;
    if (contents && Array.isArray(contents.items) && contents.items.length) return contents.items;
    return sections.map((section) => ({
      kind: String(section.kind || "item"),
      label: { card: "Emergency card", checklist: "Field checklist", note: "Saved note", manual: "Manual excerpt" }[String(section.kind || "")] || "Field item",
      title: String(section.title || "")
    }));
  };

  const renderFieldPacketPreview = (packet) => {
    const box = byId("field-packet-preview");
    if (!box) return;
    clearNode(box);
    const sections = packet && Array.isArray(packet.sections) ? packet.sections : [];
    if (!packet || !sections.length) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    box.appendChild(make("strong", { text: String(packet.title || "OffGrid field packet") }));
    const items = packetContentsItems(packet, sections);
    const total = packet.contents && packet.contents.total !== undefined ? Number(packet.contents.total) : items.length;
    box.appendChild(make("p", { className: "muted small", text: "Contents · " + String(Number.isFinite(total) ? total : items.length) + " item" + (Number(total) === 1 ? "" : "s") }));
    if (items.length) {
      const list = make("ol", { className: "contents-list" });
      items.forEach((item, index) => {
        const entry = item && typeof item === "object" ? item : { title: String(item || "") };
        list.appendChild(make("li", { className: "contents-item" }, [
          make("span", { className: "contents-kind", text: String(entry.label || entry.kind || "Field item") + ": " }),
          make("a", { href: "#field-packet-item-" + (index + 1), text: String(entry.title || "Field item") })
        ]));
      });
      box.appendChild(list);
    }
    box.appendChild(make("p", { className: "muted small", text: "Preview: each section starts on a new page when printed." }));
    sections.forEach((section, index) => {
      if (index > 0) box.appendChild(make("p", { className: "print-page-break", text: "Page break" }));
      const kindLabel = { card: "Emergency card", checklist: "Field checklist", note: "Saved note", manual: "Manual excerpt" }[String(section.kind || "")] || "Field item";
      const fullText = String(section.text || "");
      const excerpt = shortText(fullText, 220);
      box.appendChild(make("article", {
        id: "field-packet-item-" + (index + 1),
        className: "packet-section"
      }, [
        make("p", { className: "print-kind", text: kindLabel }),
        make("strong", { text: String(section.title || "") }),
        make("p", { className: "muted small", text: excerpt + (fullText.length > excerpt.length ? "…" : "") })
      ]));
    });
  };

  const renderFieldPacketPrintArea = (packet) => {
    const area = byId("field-print-area");
    if (!area || !packet) return false;
    clearNode(area);
    const sections = Array.isArray(packet.sections) ? packet.sections : [];
    if (!sections.length) return false;
    area.appendChild(make("h1", { text: String(packet.title || "OffGrid field packet") }));
    const items = packetContentsItems(packet, sections);
    if (items.length) {
      area.appendChild(make("h2", { className: "print-contents-heading", text: "Contents" }));
      const list = make("ol", { className: "print-contents" });
      items.forEach((item) => {
        const entry = item && typeof item === "object" ? item : { title: String(item || "") };
        list.appendChild(make("li", { text: String(entry.title || "") + (entry.label ? " — " + String(entry.label) : "") }));
      });
      area.appendChild(list);
    }
    sections.forEach((section) => {
      const kindLabel = { card: "Emergency card", checklist: "Field checklist", note: "Saved note", manual: "Manual excerpt" }[String(section.kind || "")] || "Field item";
      area.appendChild(make("article", { className: "print-item" }, [
        make("p", { className: "print-kind", text: kindLabel }),
        make("h2", { text: String(section.title || "") }),
        make("pre", { text: String(section.text || "") })
      ]));
    });
    area.appendChild(make("p", { className: "print-note", text: "Generated locally from OffGrid data. Check official sources and local emergency services for important decisions." }));
    return true;
  };

  const buildFieldPacket = async () => {
    setError("field-packet-error", "");
    setText("field-packet-note", "");
    const cardsBox = byId("field-packet-options");
    const libraryBox = byId("field-packet-library-options");
    if (libraryBox && !state.fieldPacketLibrary) await loadFieldPacketLibrary();
    const selection = collectFieldPacketSelection();
    if (!hasFieldPacketSelection(selection)) {
      setError("field-packet-error", "Choose at least one card, checklist, note or manual.");
      return;
    }
    const body = {
      cards: selection.cards,
      checklists: selection.checklists,
      note_paths: selection.note_paths,
      manual_ids: selection.manual_ids,
      manual_lines: selection.manual_lines
    };
    if (selection.title) body.title = selection.title;
    const button = byId("field-packet-build");
    setBusy(button, true, "Building…", "Build packet");
    setText("field-packet-note", "Building the local packet…");
    try {
      const data = await request("/api/field-mode/packet", { method: "POST", body, timeout: 60000 });
      state.fieldPacket = data && typeof data === "object" ? data : null;
      renderFieldPacketPreview(state.fieldPacket);
      const rendered = renderFieldPacketPrintArea(state.fieldPacket);
      const printBtn = byId("field-packet-print");
      if (printBtn) printBtn.disabled = !rendered;
      setFieldPacketDownloadButtons(state.fieldPacket);
      const counts = state.fieldPacket && state.fieldPacket.counts ? state.fieldPacket.counts : {};
      setText("field-packet-note", "Packet ready: " + String(counts.sections || 0) + " section" + (Number(counts.sections) === 1 ? "" : "s") + " · " + String(counts.cards || 0) + " cards, " + String(counts.checklists || 0) + " checklists, " + String(counts.notes || 0) + " notes, " + String(counts.manuals || 0) + " manuals. Print or download it.");
    } catch (error) {
      state.fieldPacket = null;
      renderFieldPacketPreview(null);
      const printBtn = byId("field-packet-print");
      if (printBtn) printBtn.disabled = true;
      setFieldPacketDownloadButtons(null);
      setText("field-packet-note", "");
      setError("field-packet-error", friendlyApiError(error, "The field packet could not be built."));
    } finally {
      setBusy(button, false, "Building…", "Build packet");
    }
  };

  const printFieldPacket = () => {
    if (!state.fieldPacket || !renderFieldPacketPrintArea(state.fieldPacket)) {
      setError("field-packet-error", "Build a packet before printing.");
      return;
    }
    if (typeof window.print === "function") {
      try {
        window.print();
        return;
      } catch (ignored) { /* fall through */ }
    }
    setText("field-packet-note", "The print dialog is not available in this browser. The packet is ready in the print area.");
  };

  const setFieldPacketDownloadButtons = (packet) => {
    const formats = [
      ["field-packet-download", "html"],
      ["field-packet-download-markdown", "markdown"],
      ["field-packet-download-text", "text"]
    ];
    formats.forEach(([id, key]) => {
      const button = byId(id);
      if (button) button.disabled = !(packet && packet[key]);
    });
  };

  const downloadFieldPacket = (format = "html") => {
    const packet = state.fieldPacket;
    const options = {
      html: { key: "html", ext: ".html", mime: "text/html", label: "HTML" },
      markdown: { key: "markdown", ext: ".md", mime: "text/markdown;charset=utf-8", label: "Markdown" },
      text: { key: "text", ext: ".txt", mime: "text/plain;charset=utf-8", label: "text" }
    };
    const choice = options[String(format || "html")] || options.html;
    if (!packet || !packet[choice.key]) {
      setError("field-packet-error", "Build a packet before downloading.");
      return;
    }
    const base = String(packet.title || "offgrid-field-packet").replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "") || "offgrid-field-packet";
    if (downloadTextFile(base + choice.ext, String(packet[choice.key]), choice.mime)) {
      setText("field-packet-note", "Field packet downloaded as " + base + choice.ext + " (" + choice.label + ").");
    }
  };

  const renderFieldKitResult = (data) => {
    const box = byId("field-kit-result");
    if (!box) return;
    clearNode(box);
    const packet = data && data.packet ? data.packet : null;
    if (!packet) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    const counts = packet.counts && typeof packet.counts === "object" ? packet.counts : {};
    box.appendChild(make("strong", { text: String(packet.title || "OffGrid field kit") }));
    box.appendChild(make("p", { className: "muted small", text: "Packet: " + String(counts.sections || 0) + " section(s): " + String(counts.cards || 0) + " cards, " + String(counts.checklists || 0) + " checklists. Print or download it below." }));
    const backup = data.backup && typeof data.backup === "object" ? data.backup : {};
    let backupLine = "Backup: skipped.";
    if (backup.ok) backupLine = "Backup: created at " + String(backup.path || "") + (backup.bytes ? " (" + formatBytes(backup.bytes) + ")" : "") + ".";
    else if (backup.error) backupLine = "Backup: failed — " + String(backup.error);
    box.appendChild(make("p", { className: "muted small", text: backupLine }));
    const pairing = data.pairing && typeof data.pairing === "object" ? data.pairing : {};
    if (pairing.code) {
      const expiry = pairing.expires_at ? " Expires " + formatTime(pairing.expires_at) + "." : " Works once.";
      box.appendChild(make("p", { className: "muted small", text: "Phone pairing code: " + String(pairing.code) + "." + expiry + " Enter it in the phone hub to pair." }));
    } else if (pairing.error) {
      box.appendChild(make("p", { className: "muted small", text: "Phone pairing: failed — " + String(pairing.error) }));
    } else {
      box.appendChild(make("p", { className: "muted small", text: "Phone pairing: skipped." }));
    }
    const warnings = Array.isArray(data.warnings) ? data.warnings : [];
    warnings.forEach((warning) => {
      box.appendChild(make("p", { className: "muted small", text: "Warning: " + String(warning) }));
    });
  };

  const buildFieldKit = async () => {
    setError("field-kit-error", "");
    setText("field-kit-note", "");
    const pathField = byId("field-kit-backup-path");
    const passField = byId("field-kit-backup-passphrase");
    const path = pathField ? String(pathField.value || "").trim() : "";
    const passphrase = passField ? String(passField.value || "") : "";
    if ((path && !passphrase) || (!path && passphrase)) {
      setError("field-kit-error", "Enter both a backup file path and a backup password, or leave both empty.");
      return;
    }
    const body = {};
    if (path) {
      body.backup_path = path;
      body.backup_passphrase = passphrase;
    }
    const button = byId("field-kit-build");
    setBusy(button, true, "Preparing…", "Prepare field kit");
    setText("field-kit-note", "Building the packet, backup and pairing code…");
    try {
      const data = await request("/api/field-mode/kit", { method: "POST", body, timeout: 300000 });
      const packet = data && data.packet ? data.packet : null;
      state.fieldPacket = packet;
      renderFieldPacketPreview(packet);
      const rendered = renderFieldPacketPrintArea(packet);
      const printBtn = byId("field-packet-print");
      if (printBtn) printBtn.disabled = !rendered;
      setFieldPacketDownloadButtons(packet);
      const counts = packet && packet.counts ? packet.counts : {};
      if (packet) {
        setText("field-packet-note", "Packet ready: " + String(counts.sections || 0) + " section" + (Number(counts.sections) === 1 ? "" : "s") + ". Print or download it.");
      }
      renderFieldKitResult(data);
      const warnings = data && Array.isArray(data.warnings) ? data.warnings : [];;
      setText("field-kit-note", warnings.length ? "Field kit ready with warnings. Review the details." : "Field kit ready: packet built, backup handled, and phone pairing code created (if available).");
      if (passField) passField.value = "";
      toast("Field kit ready.");
    } catch (error) {
      setText("field-kit-note", "");
      state.fieldPacket = null;
      renderFieldPacketPreview(null);
      renderFieldKitResult(null);
      const printBtn = byId("field-packet-print");
      if (printBtn) printBtn.disabled = true;
      setFieldPacketDownloadButtons(null);
      setError("field-kit-error", friendlyApiError(error, "The field kit could not be prepared."));
      setText("field-packet-note", "");
    } finally {
      setBusy(button, false, "Preparing…", "Prepare field kit");
    }
  };

  const setFieldVoiceStatus = (speech) => {
    const voice = byId("field-voice-status");
    if (!voice) return;
    voice.textContent = speech && typeof speech === "object" && speech.available ? "Local engine default" : "Not available";
  };

  const applyFieldAudioSettings = () => {
    const view = byId("view-field");
    if (view && view.classList) view.classList.toggle("field-large-text", Boolean(state.fieldLargeText));
    const rate = byId("field-audio-rate");
    if (rate) rate.value = String(Number(state.fieldAudioRate) || 1);
    const large = byId("field-large-text");
    if (large) large.checked = Boolean(state.fieldLargeText);
    const info = state.fieldMode || {};
    const speech = info.speech && typeof info.speech === "object" ? info.speech : {};
    setFieldVoiceStatus(speech);
  };

  const renderFieldSelection = () => {
    const info = state.fieldMode || {};
    const cards = Array.isArray(info.cards) ? info.cards : [];
    const checklists = Array.isArray(info.checklists) ? info.checklists : [];
    if (state.fieldCardId) {
      const card = cards.find((item) => String(item.id) === state.fieldCardId);
      if (card) {
        state.fieldChecklistId = "";
        showFieldDetail("card", card);
        return;
      }
      state.fieldCardId = "";
    }
    if (state.fieldChecklistId) {
      const checklist = checklists.find((item) => String(item.id) === state.fieldChecklistId);
      if (checklist) {
        showFieldDetail("checklist", checklist);
        return;
      }
      state.fieldChecklistId = "";
    }
    showFieldDetail("", null);
  };

  const renderFieldMode = (data) => {
    const info = data || {};
    state.fieldMode = info;
    setText("field-disclaimer", String(info.disclaimer || "Offline field guidance only. Call local emergency services first when needed."));
    const freshness = info.freshness && typeof info.freshness === "object" ? info.freshness : {};
    const freshnessNode = byId("field-freshness");
    if (freshnessNode) {
      const reviewed = String(freshness.reviewed_at || "");
      const age = Number(freshness.age_days);
      let line = String(freshness.message || "");
      if (!line && reviewed) line = "Field guidance was last reviewed on " + reviewed + (Number.isFinite(age) ? " (" + age + " days ago)." : ".");
      if (freshness.stale) line += " This guidance is stale. Check local advice before use.";
      freshnessNode.textContent = line;
      freshnessNode.hidden = !line;
      freshnessNode.className = freshness.stale ? "banner" : "muted small";
    }
    const reviews = info.reviews && typeof info.reviews === "object" ? info.reviews : {};
    const savedReview = String(reviews.reviewed_at || "");
    setText(
      "field-review-note",
      savedReview
        ? "Local review date saved: " + savedReview + "."
        : "No local review date saved yet."
    );
    const speech = info.speech && typeof info.speech === "object" ? info.speech : {};
    setText(
      "field-speech-status",
      (speech.available
        ? "Local speech is ready" + (speech.backend ? " (" + String(speech.backend) + ")" : "") + ". No cloud voice is used."
        : "Local speech is not configured. Text still works; no cloud voice is used.") +
        " Voice commands are typed; no microphone or cloud voice is used."
    );
    applyFieldAudioSettings();
    const banner = byId("field-power-banner");
    const power = info.power && typeof info.power === "object" ? info.power : {};
    if (banner) {
      banner.hidden = !power.heavy_jobs_paused;
      if (power.heavy_jobs_paused) {
        const detail = fieldPowerText(power);
        banner.textContent = "Heavy model work is paused to protect this computer." + (detail ? " " + detail : "");
      } else {
        banner.textContent = "";
      }
    }
    const cards = Array.isArray(info.cards) ? info.cards : [];
    const grid = byId("field-cards");
    if (grid) {
      clearNode(grid);
      if (!cards.length) grid.appendChild(make("p", { className: "empty-note", text: "No emergency cards were returned." }));
      cards.forEach((card) => {
        const id = String(card.id || "");
        const stepCount = Array.isArray(card.steps) ? card.steps.length : Number(card.step_count || 0);
        const warningCount = Array.isArray(card.do_not) ? card.do_not.length : Number(card.do_not_count || 0);
        const button = make("button", {
          type: "button",
          className: "field-card-button",
          "aria-pressed": !state.fieldChecklistId && state.fieldCardId === id ? "true" : "false",
          dataset: { cardId: id },
          on: { click: () => openFieldCard(id, false) }
        }, [
          make("strong", { text: String(card.title || id) }),
          make("span", { text: String(card.intro || "") }),
          make("span", { text: stepCount + " steps · " + warningCount + " warnings" })
        ]);
        grid.appendChild(button);
      });
    }
    const checklists = Array.isArray(info.checklists) ? info.checklists : [];
    if (state.fieldCardId && !cards.some((card) => String(card.id) === state.fieldCardId)) state.fieldCardId = "";
    if (state.fieldChecklistId && !checklists.some((item) => String(item.id) === state.fieldChecklistId)) state.fieldChecklistId = "";
    renderFieldChecklists(info);
    renderFieldSelection();
    syncFieldSelectionControls();
    renderFieldPrintOptions(info);
    renderFieldPrintArea();
    renderFieldPacketOptions(info, state.fieldPacketLibrary || null);
    const presetPanelNode = byId("field-packet-panel");
    if (presetPanelNode && presetPanelNode.open) {
      state.fieldPacketLibrary = null;
      state.fieldPacketPresets = null;
      loadFieldPacketLibrary();
      loadFieldPresets();
    }
    state.fieldPacket = null;
    renderFieldPacketPreview(null);
    const packetPrint = byId("field-packet-print");
    if (packetPrint) packetPrint.disabled = true;
    setFieldPacketDownloadButtons(null);
  };

  const markFieldReview = async () => {
    setError("field-review-error", "");
    const dateInput = byId("field-review-date");
    const dateText = String((dateInput && dateInput.value) || "").trim();
    const when = dateText ? "on " + dateText : "today";
    if (
      typeof window.confirm === "function" &&
      !window.confirm(
        "Mark field guidance as reviewed " + when + "? This saves a local review date only. It does not change the guidance text or replace local advice."
      )
    ) {
      return;
    }
    const button = byId("field-review-save");
    setBusy(button, true, "Saving…", "Mark guidance reviewed");
    try {
      const body = { confirm: true };
      if (dateText) body.reviewed_at = dateText;
      const data = await request("/api/field-mode/review", { method: "POST", body, timeout: 30000 });
      const review = data && data.review && typeof data.review === "object" ? data.review : {};
      if (dateInput) dateInput.value = "";
      try {
        await loadFieldMode();
      } catch (ignored) { /* the saved review date is still confirmed below */ }
      setText("field-review-note", "Field guidance marked reviewed on " + String(review.reviewed_at || "") + ".");
      toast("Field guidance review date saved.");
    } catch (error) {
      setError("field-review-error", friendlyApiError(error, "The review date could not be saved."));
    } finally {
      setBusy(button, false, "Saving…", "Mark guidance reviewed");
    }
  };

  const loadFieldMode = async () => {
    setError("field-error", "");
    try {
      const data = await request("/api/field-mode", { timeout: 30000 });
      renderFieldMode(data);
    } catch (error) {
      setFieldVoiceStatus(null);
      throw error;
    }
  };

  const requestFieldSpeech = async (payload, autoPlay, onDone) => {
    if (autoPlay) fieldStopAudio();
    const audioToken = Number(state.fieldAudioToken || 0);
    const speechToken = Number(state.fieldSpeechToken || 0);
    const finish = (reason) => {
      if (typeof onDone === "function") onDone(reason);
    };
    const data = await request("/api/field-mode/speech", { method: "POST", body: payload, timeout: 120000 });
    if (audioToken !== Number(state.fieldAudioToken || 0) || speechToken !== Number(state.fieldSpeechToken || 0)) {
      finish("cancelled");
      return data;
    }
    const segments = Array.isArray(data.segments) ? data.segments.filter((segment) => segment && segment.audio_base64) : [];
    if (data.ok && data.available && segments.length) {
      if (autoPlay) {
        setText("field-speech-note", "Playing with local speech…");
        playFieldAudioSegments(segments, finish);
      } else {
        setText("field-speech-note", "Local speech is ready.");
      }
    } else if (data.ok && data.available && data.audio_base64) {
      if (autoPlay) {
        setText("field-speech-note", "Playing with local speech…");
        playFieldAudio(data.audio_base64, data.mime, finish);
      } else {
        setText("field-speech-note", "Local speech is ready.");
      }
    } else {
      fieldStopAudio();
      setText(
        "field-speech-note",
        String(data.detail || data.reason || (data.available === false ? "Local speech is not available. The card text is shown above." : "Local speech returned no audio."))
      );
    }
    return data;
  };

  const openFieldCard = async (cardId, speak) => {
    const info = state.fieldMode || {};
    const cards = Array.isArray(info.cards) ? info.cards : [];
    const card = cards.find((item) => String(item.id) === String(cardId));
    if (!card) {
      setError("field-error", "That emergency card was not found.");
      return;
    }
    state.fieldCardId = String(cardId);
    state.fieldChecklistId = "";
    showFieldDetail("card", card);
    syncFieldSelectionControls();
    setText("field-speech-note", speak ? "Preparing local speech…" : "");
    setError("field-error", "");
    if (!speak) return;
    try {
      await requestFieldSpeech({ card_id: state.fieldCardId }, true);
    } catch (error) {
      setError("field-error", friendlyApiError(error, "Local speech could not be prepared."));
    }
  };

  const openFieldChecklist = async (checklistId, speak) => {
    const info = state.fieldMode || {};
    const checklists = Array.isArray(info.checklists) ? info.checklists : [];
    const key = String(checklistId || "");
    const item = checklists.find((entry) => String(entry.id) === key);
    if (!item) {
      setError("field-error", "That checklist was not found.");
      return;
    }
    state.fieldChecklistId = key;
    state.fieldCardId = "";
    showFieldDetail("checklist", item);
    syncFieldSelectionControls();
    setText("field-speech-note", speak ? "Preparing local speech…" : "");
    setError("field-error", "");
    const row = byId("field-checklist-" + key);
    if (row && typeof row.scrollIntoView === "function") {
      try { row.scrollIntoView({ behavior: "smooth", block: "nearest" }); } catch (ignored) { /* ignore */ }
    }
    if (!speak) return;
    try {
      await requestFieldSpeech({ checklist_id: key }, true);
    } catch (error) {
      setError("field-error", friendlyApiError(error, "Local speech could not be prepared."));
    }
  };

  const readCurrentFieldItem = async () => {
    if (state.fieldChecklistId) {
      await openFieldChecklist(state.fieldChecklistId, true);
      return;
    }
    if (state.fieldCardId) {
      await openFieldCard(state.fieldCardId, true);
      return;
    }
    setError("field-error", "Choose an emergency card or checklist first.");
  };

  const handleFieldCommand = async (event) => {
    event.preventDefault();
    setError("field-error", "");
    setText("field-command-note", "");
    const input = byId("field-command-input");
    const text = input ? input.value.trim() : "";
    if (!text) {
      setError("field-error", "Type a command first.");
      return;
    }
    const form = byId("field-command-form");
    const submit = form ? form.querySelector("button[type=submit]") : null;
    setBusy(submit, true, "Running…", "Run command");
    try {
      const data = await request("/api/field-mode/voice", { method: "POST", body: { text }, timeout: 30000 });
      const intent = String(data.intent || "unknown");
      const target = String(data.target || "");
      const sequence = fieldSequence();
      const ids = sequence.filter((item) => item.kind === "card").map((item) => item.id);
      const currentKey = state.fieldChecklistId
        ? "checklist:" + state.fieldChecklistId
        : state.fieldCardId ? "card:" + state.fieldCardId : "";
      const currentIndex = sequence.findIndex((item) => item.kind + ":" + item.id === currentKey);
      let note = "";
      if (intent === "stop") {
        fieldStopAudio();
        note = "Audio stopped.";
      } else if (intent === "next" || intent === "previous") {
        if (!sequence.length) throw new Error("No field cards or checklists are loaded.");
        let nextIndex = currentIndex;
        if (intent === "next") nextIndex = currentIndex < 0 ? 0 : (currentIndex + 1) % sequence.length;
        else nextIndex = currentIndex < 0 ? sequence.length - 1 : (currentIndex - 1 + sequence.length) % sequence.length;
        const item = sequence[nextIndex];
        if (item.kind === "card") await openFieldCard(item.id, true);
        else await openFieldChecklist(item.id, true);
        note = "Opened " + item.title + ".";
      } else if (intent === "repeat") {
        const item = currentIndex >= 0 ? sequence[currentIndex] : sequence[0];
        if (!item) throw new Error("No field cards or checklists are loaded.");
        if (item.kind === "card") await openFieldCard(item.id, true);
        else await openFieldChecklist(item.id, true);
        note = "Repeating " + (item.kind === "checklist" ? "the current checklist." : "the current emergency card.");
      } else if (intent === "emergency") {
        const id = ids.includes("first_aid") ? "first_aid" : ids[0];
        if (id) {
          await openFieldCard(id, true);
          note = "Opened first aid. Choose water, fire or power if needed.";
        }
      } else if (ids.includes(target || intent)) {
        await openFieldCard(target || intent, true);
        note = "Opened " + String(intent).replace(/_/g, " ") + ".";
      } else {
        note = "Unknown command. Try next, previous, repeat, stop, emergency, first aid, water, fire or power.";
      }
      setText("field-command-note", note);
      if (input && data.known) input.value = "";
    } catch (error) {
      setText("field-command-note", "");
      setError("field-error", friendlyApiError(error, "The field command could not run."));
    } finally {
      setBusy(submit, false, "Running…", "Run command");
    }
  };

  const bindField = () => {
    const refresh = byId("field-refresh");
    if (refresh) refresh.addEventListener("click", () => loadFieldMode().catch((error) => setError("field-error", friendlyApiError(error, "Field mode could not load."))));
    const commandForm = byId("field-command-form");
    if (commandForm) commandForm.addEventListener("submit", handleFieldCommand);
    const readAloud = byId("field-read-aloud");
    if (readAloud) readAloud.addEventListener("click", () => {
      readCurrentFieldItem().catch((error) => setError("field-error", friendlyApiError(error, "Local speech could not be prepared.")));
    });
    const stopAudio = byId("field-stop-audio");
    if (stopAudio) stopAudio.addEventListener("click", () => {
      fieldStopAudio();
      setText("field-speech-note", "Audio stopped.");
    });
    const rate = byId("field-audio-rate");
    if (rate) rate.addEventListener("change", () => {
      const value = Number(rate.value);
      state.fieldAudioRate = Number.isFinite(value) && value > 0 ? value : 1;
      if (state.fieldAudio) {
        try { state.fieldAudio.playbackRate = state.fieldAudioRate; } catch (ignored) { /* ignore */ }
      }
      setText("field-speech-note", "Read-aloud speed set to " + formatNumber(state.fieldAudioRate, 1) + "×.");
    });
    const large = byId("field-large-text");
    if (large) large.addEventListener("change", () => {
      state.fieldLargeText = Boolean(large.checked);
      applyFieldAudioSettings();
      setText("field-speech-note", state.fieldLargeText ? "Large text is on." : "Large text is off.");
    });
    const printTop = byId("field-print");
    if (printTop) printTop.addEventListener("click", printSelectedField);
    const printBtn = byId("field-print-btn");
    if (printBtn) printBtn.addEventListener("click", printSelectedField);
    const packetPanel = byId("field-packet-panel");
    if (packetPanel) packetPanel.addEventListener("toggle", () => {
      if (packetPanel.open === false) return;
      state.fieldPacketLibrary = null;
      state.fieldPacketPresets = null;
      loadFieldPacketLibrary();
      loadFieldPresets();
    });
    const presetUse = byId("field-preset-use");
    if (presetUse) presetUse.addEventListener("click", useFieldPreset);
    const presetSave = byId("field-preset-save");
    if (presetSave) presetSave.addEventListener("click", saveFieldPreset);
    const presetDelete = byId("field-preset-delete");
    if (presetDelete) presetDelete.addEventListener("click", deleteFieldPreset);
    const kitBuild = byId("field-kit-build");
    if (kitBuild) kitBuild.addEventListener("click", buildFieldKit);
    const packetBuild = byId("field-packet-build");
    if (packetBuild) packetBuild.addEventListener("click", buildFieldPacket);
    const packetPrint = byId("field-packet-print");
    if (packetPrint) packetPrint.addEventListener("click", printFieldPacket);
    const packetDownload = byId("field-packet-download");
    if (packetDownload) packetDownload.addEventListener("click", () => downloadFieldPacket("html"));
    const packetMarkdown = byId("field-packet-download-markdown");
    if (packetMarkdown) packetMarkdown.addEventListener("click", () => downloadFieldPacket("markdown"));
    const packetText = byId("field-packet-download-text");
    if (packetText) packetText.addEventListener("click", () => downloadFieldPacket("text"));
    const presetSelect = byId("field-preset-select");
    if (presetSelect) presetSelect.addEventListener("change", updateFieldPresetSummary);
    const reviewSave = byId("field-review-save");
    if (reviewSave) reviewSave.addEventListener("click", markFieldReview);
  };
