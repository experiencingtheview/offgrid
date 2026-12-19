/* OffGrid Command Center: library and notes. */
"use strict";

  /* ---------------------------------------------------------------- */
  /* Library                                                         */
  /* ---------------------------------------------------------------- */

  const noteTags = (note) => {
    if (Array.isArray(note && note.tags)) return note.tags.map((tag) => String(tag)).filter(Boolean);
    return splitTags(note && note.tags);
  };

  const renderNoteRelated = (note) => {
    const box = byId("library-note-related");
    if (!box) return;
    clearNode(box);
    if (!note) {
      box.hidden = true;
      return;
    }
    const tags = noteTags(note);
    const words = keywordSet([String(note.title || ""), tags.join(" ")].join(" "));
    if (!words.size) {
      box.hidden = true;
      return;
    }
    const info = state.library || {};
    const matches = (title) => {
      const candidate = keywordSet(title);
      if (!candidate.size) return false;
      for (const word of words) {
        if (candidate.has(word)) return true;
      }
      return false;
    };
    const manuals = (Array.isArray(info.manuals) ? info.manuals : []).filter((manual) => matches(manual.title || manual.source_name || "")).slice(0, 4);
    const learning = state.learning || {};
    const topicRows = (Array.isArray(learning.topics) && learning.topics.length ? learning.topics : Array.isArray(learning.plan) ? learning.plan : []).filter((topic) => matches(topic.title || topic.topic_title || "")).slice(0, 4);
    box.hidden = false;
    box.appendChild(make("strong", { text: "Related to “" + String(note.title || "note") + "”" }));
    if (!manuals.length && !topicRows.length) {
      box.appendChild(make("p", { className: "muted small", text: "No matching topics or manual titles yet." }));
      return;
    }
    if (topicRows.length) {
      const row = make("div", { className: "button-row wrap" });
      row.appendChild(make("span", { className: "muted small", text: "Topics:" }));
      topicRows.forEach((topic) => {
        const id = String(topic.topic_id || topic.id || "");
        row.appendChild(make("button", {
          type: "button",
          className: "button small secondary",
          text: String(topic.title || id || "Topic"),
          disabled: !id,
          on: { click: () => { showView("learn"); startLesson(id); } }
        }));
      });
      box.appendChild(row);
    }
    if (manuals.length) {
      const row = make("div", { className: "button-row wrap" });
      row.appendChild(make("span", { className: "muted small", text: "Manuals:" }));
      manuals.forEach((manual) => {
        const id = String(manual.id || "");
        row.appendChild(make("button", {
          type: "button",
          className: "button small secondary",
          text: String(manual.title || manual.source_name || id || "Manual"),
          disabled: !id,
          on: { click: () => openManual(id, String(manual.title || "Manual")) }
        }));
      });
      box.appendChild(row);
    }
  };

  const trashKindLabel = (kind) => ({ note: "Note", manual: "Manual", chat: "Chat" }[String(kind || "")] || "Item");

  const renderTrash = (data) => {
    const items = Array.isArray(data && data.items) ? data.items : [];
    state.trash = items;
    const retentionDays = Number(data && data.retention_days) || 30;
    const retention = byId("trash-retention");
    if (retention) retention.textContent = "Deleted notes, manuals and saved chats stay here for undo. Items older than " + retentionDays + " days are removed automatically. Emptying the trash cannot be undone.";
    setText("trash-count", items.length ? "(" + items.length + ")" : "");
    const box = byId("trash-list");
    if (!box) return;
    clearNode(box);
    if (!items.length) {
      box.appendChild(make("p", { className: "empty-note", text: "Trash is empty." }));
      return;
    }
    items.forEach((item) => {
      const id = String(item.id || "");
      const expiry = item.expires_at ? "expires " + formatTime(item.expires_at) + (item.expiring_soon ? " (soon)" : "") : "";
      const detail = [
        trashKindLabel(item.kind),
        item.detail || "",
        item.deleted_at ? "deleted " + formatTime(item.deleted_at) : "",
        expiry
      ].filter(Boolean).join(" · ");
      const preview = item.preview && typeof item.preview === "object" ? item.preview : null;
      const previewText = preview && preview.text ? shortText(preview.text, 150) : "";
      box.appendChild(make("div", { className: "list-item" }, [
        make("div", { className: "item-main" }, [
          make("strong", { text: String(item.title || "Deleted item") }),
          make("span", { className: "item-detail", text: detail }),
          previewText ? make("span", { className: "item-detail", text: "Preview: " + previewText }) : null,
          item.expiring_soon ? make("span", { className: "item-detail", text: "This item will be removed soon. Restore it to keep it." }) : null
        ]),
        make("div", { className: "item-actions" }, [
          make("button", { type: "button", className: "button small secondary", text: "Preview", disabled: !id, on: { click: () => previewTrashEntry(item) } }),
          make("button", { type: "button", className: "button small primary", text: "Restore", disabled: !id, on: { click: () => restoreTrashEntry(item) } }),
          make("button", { type: "button", className: "button small danger", text: "Delete forever", disabled: !id, on: { click: () => deleteTrashEntry(item) } })
        ])
      ]));
    });
  };

  const renderTrashPreview = (item) => {
    const box = byId("trash-preview");
    if (!box || !item) return;
    clearNode(box);
    box.hidden = false;
    const preview = item.preview && typeof item.preview === "object" ? item.preview : {};
    box.appendChild(make("strong", { text: "Trash preview: " + String(item.title || "Deleted item") }));
    const detail = [
      trashKindLabel(item.kind),
      item.detail || "",
      item.deleted_at ? "deleted " + formatTime(item.deleted_at) : "",
      item.expires_at ? "expires " + formatTime(item.expires_at) : ""
    ].filter(Boolean).join(" · ");
    box.appendChild(make("p", { className: "muted small", text: detail }));
    if (preview.count !== undefined) {
      box.appendChild(make("p", { className: "muted small", text: String(preview.count) + " " + String(preview.unit || "items") + (preview.chars !== undefined ? " · " + String(preview.chars) + " characters" : "") + (preview.truncated ? " · preview shortened" : "") }));
    }
    box.appendChild(make("pre", { className: "reader-box", text: String(preview.text || "(no preview text)") }));
  };

  const previewTrashEntry = async (item) => {
    if (!item || !item.id) return;
    setError("trash-error", "");
    try {
      const data = await request("/api/trash/preview?id=" + encodeURIComponent(String(item.id)), { timeout: 30000 });
      renderTrashPreview(data && data.item ? data.item : item);
    } catch (error) {
      setError("trash-error", friendlyApiError(error, "That trash preview could not load."));
    }
  };

  const restoreTrashById = async (trash) => {
    const id = String((trash && trash.id) || "");
    if (!id) return "";
    const data = await request("/api/trash/restore", { method: "POST", body: { id }, timeout: 60000 });
    const kind = String(data.kind || (trash && trash.kind) || "");
    if (kind === "chat") {
      const history = await request("/api/chat/history", { timeout: 30000 });
      applyChatThreads(history);
      state.chatMessages = chatMessagesFrom(history && Array.isArray(history.messages) ? history.messages : []);
      renderChatMemory(history && history.memory ? history.memory : null);
      renderHomeChat();
      renderChatThreads();
      await loadTrash();
    } else {
      await loadLibrary();
    }
    toast(trashKindLabel(kind) + " restored.");
    return kind;
  };

  const loadTrash = async () => {
    setError("trash-error", "");
    const data = await request("/api/trash", { timeout: 30000 });
    renderTrash(data);
  };

  const restoreTrashEntry = async (item) => {
    if (!item || !item.id) return;
    if (!window.confirm("Restore “" + String(item.title || "this item") + "” from the trash?")) return;
    setError("trash-error", "");
    setText("trash-note", "Restoring…");
    try {
      const kind = await restoreTrashById(item);
      setText("trash-note", trashKindLabel(kind) + " restored: “" + String(item.title || "item") + "”.");
      const previewBox = byId("trash-preview");
      if (previewBox) previewBox.hidden = true;
    } catch (error) {
      setText("trash-note", "");
      setError("trash-error", friendlyApiError(error, "The item could not be restored."));
    }
  };

  const deleteTrashEntry = async (item) => {
    if (!item || !item.id) return;
    if (!window.confirm("Delete “" + String(item.title || "this item") + "” forever? This cannot be undone.")) return;
    setError("trash-error", "");
    try {
      await request("/api/trash/delete", { method: "POST", body: { id: String(item.id) }, timeout: 30000 });
      setText("trash-note", "Item deleted forever.");
      await loadTrash();
    } catch (error) {
      setError("trash-error", friendlyApiError(error, "The item could not be deleted."));
    }
  };

  const clearTrash = async () => {
    if (!window.confirm("Empty the trash? All deleted notes, manuals and chats in it will be removed forever.")) return;
    setError("trash-error", "");
    try {
      const data = await request("/api/trash/clear", { method: "POST", body: { confirm: true }, timeout: 30000 });
      setText("trash-note", data && data.cleared ? "Trash emptied." : "Trash was already empty.");
      await loadTrash();
    } catch (error) {
      setError("trash-error", friendlyApiError(error, "The trash could not be emptied."));
    }
  };

  const renderLibraryNotes = (info) => {
    const box = byId("library-notes");
    if (!box) return;
    clearNode(box);
    const data = info || {};
    const notes = Array.isArray(data.notes) ? data.notes : [];
    const filter = String(state.libraryNoteFilter || "").trim().toLowerCase();
    const filtered = notes.filter((note) => {
      if (!filter) return true;
      return [note.title || "", note.path || "", note.preview || "", noteTags(note).join(" ")].join(" ").toLowerCase().includes(filter);
    });
    if (!notes.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No saved notes yet. Add one with the note form below." }));
      return;
    }
    if (!filtered.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No notes match that filter." }));
      return;
    }
    filtered.slice(0, 30).forEach((note) => {
      const path = String(note.path || "");
      const title = String(note.title || "Saved note");
      const tags = noteTags(note);
      const detail = [
        tags.length ? "tags: " + tags.join(", ") : "",
        note.updated_at ? formatTime(note.updated_at) : "",
        shortText(note.preview || note.text || "", 120)
      ].filter(Boolean).join(" · ");
      box.appendChild(
        make("div", { className: "list-item" }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: title }),
            make("span", { className: "item-detail", text: detail })
          ]),
          make("div", { className: "item-actions" }, [
            make("button", { type: "button", className: "button small secondary", text: "Edit", disabled: !path, on: { click: () => openLibraryNoteForEdit(note) } }),
            make("button", { type: "button", className: "button small danger", text: "Delete", disabled: !path, on: { click: () => deleteLibraryNote(note) } })
          ])
        ])
      );
    });
  };

  const noteDraftKey = (path) => {
    const clean = String(path || "").trim();
    return clean && clean !== "new" ? clean : "new";
  };

  const noteDrafts = () => {
    if (!state.noteDrafts || typeof state.noteDrafts !== "object") state.noteDrafts = {};
    return state.noteDrafts;
  };

  const readNoteDraft = (path) => {
    const draft = noteDrafts()[noteDraftKey(path)];
    return draft && typeof draft === "object" ? { ...draft } : null;
  };

  const loadNoteDrafts = async () => {
    try {
      const data = await request("/api/library/notes/drafts", { timeout: 30000 });
      const map = {};
      (Array.isArray(data && data.drafts) ? data.drafts : []).forEach((item) => {
        if (item && item.key) map[String(item.key)] = { ...item };
      });
      state.noteDrafts = map;
    } catch (ignored) { /* drafts stay optional if the endpoint is unavailable */ }
  };

  const fetchNoteDraft = async (path) => {
    const key = noteDraftKey(path);
    try {
      const data = await request("/api/library/notes/drafts?key=" + encodeURIComponent(key), { timeout: 30000 });
      const draft = data && data.draft && typeof data.draft === "object" ? data.draft : null;
      if (draft) noteDrafts()[key] = { ...draft };
      else delete noteDrafts()[key];
      return draft;
    } catch (ignored) {
      return null;
    }
  };

  const writeNoteDraft = async (path, draft) => {
    const key = noteDraftKey(path);
    const title = String((draft && draft.title) || "");
    const text = String((draft && draft.text) || "");
    const tags = splitTags(draft && draft.tags);
    if (!title.trim() && !text.trim()) {
      delete noteDrafts()[key];
      try {
        await request("/api/library/notes/drafts/delete", { method: "POST", body: { key }, timeout: 30000 });
      } catch (ignored) { /* empty draft cleanup is best effort */ }
      return false;
    }
    const data = await request("/api/library/notes/drafts", {
      method: "POST",
      body: { key, title, text, tags },
      timeout: 30000
    });
    const saved = data && typeof data === "object" ? { ...data } : {};
    noteDrafts()[key] = saved;
    return true;
  };

  const clearNoteDraft = async (path) => {
    const key = noteDraftKey(path);
    delete noteDrafts()[key];
    const actions = byId("library-note-draft-actions");
    const note = byId("library-note-draft-note");
    if (actions) actions.hidden = true;
    if (note) note.textContent = "";
    try {
      await request("/api/library/notes/drafts/delete", { method: "POST", body: { key }, timeout: 30000 });
    } catch (ignored) { /* draft cleanup is best effort */ }
  };

  const currentNoteDraft = () => ({
    title: byId("library-note-title") ? byId("library-note-title").value : "",
    tags: byId("library-note-tags") ? byId("library-note-tags").value : "",
    text: byId("library-note-text") ? byId("library-note-text").value : "",
    saved_at: new Date().toISOString()
  });

  const refreshNoteDraftPrompt = () => {
    const path = String(state.libraryEditingPath || "");
    const draft = readNoteDraft(path);
    const actions = byId("library-note-draft-actions");
    const note = byId("library-note-draft-note");
    const current = currentNoteDraft();
    const hasDraft = Boolean(draft && (
      String(draft.text || "").trim() ||
      String(draft.title || "").trim() ||
      String(draft.preview || "").trim() ||
      Number(draft.bytes || 0) > 0
    ));
    const draftTags = splitTags(Array.isArray(draft && draft.tags) ? draft.tags.join(",") : (draft && draft.tags) || "").join(", ");
    const currentTags = splitTags(current.tags).join(", ");
    const draftTitle = String((draft && draft.title) || "").trim();
    const currentTitle = String(current.title || "").trim();
    let differs = false;
    if (hasDraft) {
      if (draft.text === undefined) {
        differs = Boolean(String(current.text || "").trim()) || draftTitle !== currentTitle || draftTags !== currentTags || Boolean(String(draft.preview || "").trim()) || Number(draft.bytes || 0) > 0;
      } else {
        differs = String(draft.text || "") !== String(current.text || "") || draftTitle !== currentTitle || draftTags !== currentTags;
      }
    }
    if (actions) actions.hidden = !differs;
    if (note) {
      if (differs) {
        note.textContent = "Saved draft found on disk" + (draft.updated_at || draft.saved_at ? " from " + formatTime(draft.updated_at || draft.saved_at) : "") + ". Restore it or discard it.";
      } else if (!hasDraft) {
        note.textContent = "";
      }
    }
  };

  const scheduleNoteDraftSave = () => {
    if (state.libraryDraftTimer) window.clearTimeout(state.libraryDraftTimer);
    state.libraryDraftTimer = window.setTimeout(() => {
      state.libraryDraftTimer = 0;
      const draft = currentNoteDraft();
      const path = String(state.libraryEditingPath || "");
      if (!String(draft.title || "").trim() && !String(draft.text || "").trim()) {
        clearNoteDraft(path);
        return;
      }
      setText("library-note-draft-note", "Saving draft to disk…");
      writeNoteDraft(path, draft).then((saved) => {
        if (saved) setText("library-note-draft-note", "Draft saved on disk " + formatTime(new Date().toISOString()) + ". Save the note to keep it.");
      }).catch((error) => {
        setText("library-note-draft-note", "Draft could not be saved: " + friendlyApiError(error, "disk write failed"));
      });
    }, 400);
  };

  const showNoteUndo = (path, version, note) => {
    state.noteUndoPath = String(path || "");
    state.noteUndoVersion = String(version || "");
    const button = byId("library-note-undo");
    if (button) button.hidden = !state.noteUndoPath;
    if (note) setText("library-note-undo-note", note);
  };

  const hideNoteUndo = () => {
    state.noteUndoPath = "";
    state.noteUndoVersion = "";
    const button = byId("library-note-undo");
    if (button) button.hidden = true;
    setText("library-note-undo-note", "");
  };

  const undoLibraryNote = async () => {
    const path = String(state.noteUndoPath || "");
    if (!path) {
      setText("library-note-undo-note", "No saved edit is ready to undo.");
      return;
    }
    setError("library-error", "");
    const button = byId("library-note-undo");
    setBusy(button, true, "Undoing…", "Undo last edit");
    try {
      const body = { path };
      if (state.noteUndoVersion) body.expected_version = state.noteUndoVersion;
      const data = await request("/api/library/notes/undo", { method: "POST", body, timeout: 30000 });
      const note = data && data.note ? data.note : data || {};
      hideNoteUndo();
      setText("library-note-note", "Undid the last edit to “" + String(note.title || path) + "”.");
      toast("Note edit undone.");
      if (String(state.libraryEditingPath || "") === path) resetLibraryNoteForm();
      await loadLibrary();
    } catch (error) {
      setText("library-note-undo-note", "");
      setError("library-error", friendlyApiError(error, "The last edit could not be undone."));
    } finally {
      setBusy(button, false, "Undoing…", "Undo last edit");
      if (!state.noteUndoPath && button) button.hidden = true;
    }
  };

  const fetchLibraryNote = async (note) => {
    if (note && typeof note.text === "string") {
      return { text: note.text.replace(/\s+$/, "") + "\n", version: String(note.version || "") };
    }
    const data = await request("/api/library/notes/read", {
      method: "POST",
      body: { path: String((note && note.path) || "") },
      timeout: 30000
    });
    const clean = data && typeof data.note === "object" && data.note ? data.note : data;
    const text = String((clean && typeof clean.text === "string" && clean.text) || "");
    if (!text.trim()) throw new Error("The saved note text is empty.");
    return {
      text: text.replace(/\s+$/, "") + "\n",
      version: String((clean && clean.version) || (data && data.version) || (note && note.version) || "")
    };
  };

  const openLibraryNoteForEdit = async (note) => {
    if (!note || !note.path) return;
    setError("library-error", "");
    const conflict = byId("library-note-conflict");
    const conflictActions = byId("library-note-conflict-actions");
    if (conflict) { conflict.hidden = true; conflict.textContent = ""; }
    if (conflictActions) conflictActions.hidden = true;
    hideNoteUndo();
    state.libraryEditingPath = String(note.path);
    state.libraryNoteVersion = String(note.version || "");
    if (byId("library-note-title")) byId("library-note-title").value = String(note.title || "");
    if (byId("library-note-tags")) byId("library-note-tags").value = noteTags(note).join(", ");
    if (byId("library-note-overwrite")) byId("library-note-overwrite").checked = false;
    setText("library-note-note", "Loading “" + String(note.title || note.path) + "” for editing…");
    const form = byId("library-note-form");
    const details = closestDetails(form);
    if (details) details.open = true;
    const cancel = byId("library-note-cancel");
    if (cancel) cancel.hidden = false;
    const box = byId("library-note-text");
    try {
      const loaded = await fetchLibraryNote(note);
      if (box) box.value = loaded.text;
      if (loaded.version) state.libraryNoteVersion = loaded.version;
    } catch (error) {
      resetLibraryNoteForm();
      setText("library-note-note", "");
      setError("library-error", friendlyApiError(error, "The full note could not be loaded for editing."));
      return;
    }
    setText("library-note-note", "Editing “" + String(note.title || note.path) + "”. Save to update this note.");
    renderNoteRelated(note);
    await fetchNoteDraft(note.path);
    refreshNoteDraftPrompt();
    try {
      const undo = await request("/api/library/notes/undo?path=" + encodeURIComponent(String(note.path)), { timeout: 30000 });
      if (undo && undo.available && !undo.conflict) {
        showNoteUndo(undo.path || note.path, undo.current_version || "", "Last edit can be undone once" + (undo.previous_title ? ": back to “" + String(undo.previous_title) + "”" : "") + ".");
      }
    } catch (ignored) { /* undo availability is optional */ }
    if (box && typeof box.focus === "function") box.focus();
  };

  const resetLibraryNoteForm = () => {
    state.libraryEditingPath = "";
    state.libraryNoteVersion = "";
    if (byId("library-note-title")) byId("library-note-title").value = "";
    if (byId("library-note-tags")) byId("library-note-tags").value = "";
    if (byId("library-note-text")) byId("library-note-text").value = "";
    if (byId("library-note-overwrite")) byId("library-note-overwrite").checked = false;
    const cancel = byId("library-note-cancel");
    if (cancel) cancel.hidden = true;
    const related = byId("library-note-related");
    if (related) related.hidden = true;
    const conflict = byId("library-note-conflict");
    const conflictActions = byId("library-note-conflict-actions");
    if (conflict) { conflict.hidden = true; conflict.textContent = ""; }
    if (conflictActions) conflictActions.hidden = true;
    const draftNote = byId("library-note-draft-note");
    const draftActions = byId("library-note-draft-actions");
    if (draftNote) draftNote.textContent = "";
    if (draftActions) draftActions.hidden = true;
  };

  const deleteLibraryNote = async (note) => {
    if (!note || !note.path) return;
    if (!window.confirm("Delete saved note “" + String(note.title || note.path) + "”? This removes the local note file.")) return;
    setError("library-error", "");
    try {
      const data = await request("/api/library/notes/delete", {
        method: "POST",
        body: { path: String(note.path), confirm: true },
        timeout: 30000
      });
      if (state.libraryEditingPath === String(note.path)) resetLibraryNoteForm();
      const trashed = data && data.trash ? data.trash : null;
      toast(trashed ? "Note moved to the trash." : "Note deleted.", false, trashed ? {
        label: "Undo",
        onClick: () => restoreTrashById(trashed)
      } : null);
      await loadLibrary();
    } catch (error) {
      setError("library-error", friendlyApiError(error, "The note could not be deleted."));
    }
  };

  const renderLibrary = (data) => {
    const info = data || {};
    state.library = info;
    const noteFilter = byId("library-note-filter");
    if (noteFilter && noteFilter.value !== state.libraryNoteFilter) noteFilter.value = state.libraryNoteFilter || "";
    const manualQuery = byId("library-manual-query");
    if (manualQuery && !manualQuery.value && state.libraryManualQuery) manualQuery.value = state.libraryManualQuery;
    const libQuery = byId("library-query");
    if (libQuery && !libQuery.value && state.libraryQuery) libQuery.value = state.libraryQuery;
    renderLibraryNotes(info);
    const stats = info.stats || {};
    const bits = [];
    if (stats.files !== undefined) bits.push(stats.files + " files");
    if (stats.text_files !== undefined) bits.push(stats.text_files + " searchable");
    else if (stats.searchable !== undefined) bits.push(stats.searchable + " searchable");
    if (stats.entries !== undefined) bits.push(stats.entries + " collections");
    if (info.root) bits.push("Folder: " + info.root);
    setText("library-stats", bits.length ? bits.join(" · ") : "Your offline references and local notes.");
    const collectionsBox = byId("library-collections");
    if (collectionsBox) {
      clearNode(collectionsBox);
      const collections = Array.isArray(info.entries) ? info.entries : Array.isArray(info.collections) ? info.collections : [];
      if (!collections.length) collectionsBox.appendChild(make("li", { text: "Collections can be added by the library tools; local notes work right away." }));
      collections.forEach((entry) => {
        const label = typeof entry === "string" ? entry : (entry.title || entry.name || entry.id || "Collection") + (entry.description ? " — " + entry.description : "");
        collectionsBox.appendChild(make("li", { text: String(label) }));
      });
    }
    const downloaded = Array.isArray(info.downloaded) ? info.downloaded : [];
    const container = byId("library-results");
    if (container && !container.childNodes.length) {
      if (downloaded.length) {
        clearNode(container);
        downloaded.slice(0, 20).forEach((item) => {
          const path = String(item.path || item.relative_path || item);
          const title = typeof item === "string" ? item : item.title || path;
          container.appendChild(
            make("div", { className: "list-item" }, [
              make("div", { className: "item-main" }, [make("strong", { text: title }), make("span", { className: "item-detail", text: path })]),
              make("div", { className: "item-actions" }, [
                make("button", {
                  type: "button",
                  className: "button small secondary",
                  text: "Open",
                  on: { click: () => openLibraryFile(path) }
                })
              ])
            ])
          );
        });
      }
    }
    renderManuals(info);
  };

  const renderManuals = (info) => {
    const pdfNote = byId("library-manual-pdf-note");
    if (pdfNote) {
      pdfNote.textContent = info.pdf_import_available
        ? "PDF import is available with the local PDF text tool."
        : "PDF import needs the local pdftotext tool. Text, Markdown, HTML and EPUB still work.";
    }
    const box = byId("library-manuals");
    if (!box) return;
    clearNode(box);
    const manuals = Array.isArray(info.manuals) ? info.manuals : [];
    if (state.openManualId && !manuals.some((manual) => String(manual && manual.id) === String(state.openManualId))) {
      clearManualReader();
    }
    if (!manuals.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No imported manuals yet. Add a local file above." }));
      return;
    }
    manuals.forEach((manual) => {
      const id = String(manual.id || "");
      const title = String(manual.title || manual.source_name || id || "Manual");
      const detail = [manual.source_type || "document", manual.source_name || "", manual.imported_at ? formatTime(manual.imported_at) : ""].filter(Boolean).join(" · ");
      box.appendChild(
        make("div", { className: "list-item" }, [
          make("div", { className: "item-main" }, [make("strong", { text: title }), make("span", { className: "item-detail", text: detail })]),
          make("div", { className: "item-actions" }, [
            make("button", {
              type: "button",
              className: "button small secondary",
              text: "Read",
              disabled: !id,
              on: { click: () => openManual(id, title) }
            }),
            make("button", {
              type: "button",
              className: "button small danger",
              text: "Remove",
              disabled: !id,
              on: { click: () => removeManual(id, title) }
            })
          ])
        ])
      );
    });
  };

  const clearManualReader = () => {
    state.openManualId = "";
    setText("library-manual-reader-title", "");
    setText("library-manual-reader", "");
  };

  const openManual = async (manualId, title) => {
    setError("library-error", "");
    if (!manualId) return;
    state.openManualId = String(manualId);
    setText("library-manual-reader-title", "Loading " + (title || "manual") + "…");
    setText("library-manual-reader", "");
    try {
      const data = await request("/api/library/manuals/read?id=" + encodeURIComponent(manualId) + "&offset=1&limit=200", { timeout: 30000 });
      const total = data.total_lines !== undefined ? " · " + Number(data.total_lines) + " lines total" : "";
      setText("library-manual-reader-title", String(data.title || title || manualId) + (data.path ? " · " + String(data.path) : "") + total);
      setText("library-manual-reader", String(data.text || "(empty document)"));
      const reader = byId("library-manual-reader");
      if (reader) reader.scrollTop = 0;
    } catch (error) {
      clearManualReader();
      setError("library-error", friendlyApiError(error, "That manual could not be read."));
    }
  };

  const removeManual = async (manualId, title) => {
    if (!manualId) return;
    if (!window.confirm("Remove imported manual “" + String(title || manualId) + "”? The original file stays where it was. You can restore it from Recently deleted in Library.")) return;
    setError("library-error", "");
    try {
      const data = await request("/api/library/manuals/remove", { method: "POST", body: { id: manualId }, timeout: 30000 });
      const trashed = data && data.trash ? data.trash : null;
      toast(trashed ? "Manual moved to the trash." : "Manual removed.", false, trashed ? {
        label: "Undo",
        onClick: () => restoreTrashById(trashed)
      } : null);
      setText("library-manual-note", "Removed “" + String(title || manualId) + "”.");
      if (String(state.openManualId || "") === String(manualId)) clearManualReader();
      await loadLibrary();
    } catch (error) {
      setError("library-error", friendlyApiError(error, "The manual could not be removed."));
    }
  };

  const loadLibrary = async () => {
    setError("library-error", "");
    const data = await request("/api/library");
    renderLibrary(data);
    await loadNoteDrafts();
    if (!state.libraryEditingPath) {
      if (readNoteDraft("")) await fetchNoteDraft("");
      refreshNoteDraftPrompt();
    }
    try {
      renderTrash(await request("/api/trash", { timeout: 30000 }));
    } catch (ignored) {
      setText("trash-note", "Trash could not load.");
    }
  };

  const openLibraryFile = async (path) => {
    setError("library-error", "");
    if (!path) return;
    setText("library-reader-path", "Loading " + path + "…");
    setText("library-reader", "");
    try {
      const data = await request("/api/library/read", {
        method: "POST",
        body: { path, offset: 1, limit: 200 },
        timeout: 30000
      });
      const text = typeof data === "string" ? data : data.text || data.content || "(empty file)";
      const shownPath = typeof data === "object" && data.path ? data.path : path;
      setText("library-reader-path", shownPath);
      setText("library-reader", text);
      const reader = byId("library-reader");
      if (reader) reader.scrollTop = 0;
    } catch (error) {
      setText("library-reader-path", "Could not read " + path);
      setText("library-reader", "");
      setError("library-error", friendlyApiError(error, "That file could not be read."));
    }
  };

  const bindLibrary = () => {
    const refresh = byId("library-refresh");
    if (refresh) refresh.addEventListener("click", () => loadLibrary().catch((error) => setError("library-error", friendlyApiError(error, "Library could not load."))));
    const trashRefresh = byId("trash-refresh");
    if (trashRefresh) trashRefresh.addEventListener("click", () => loadTrash().catch((error) => setError("trash-error", friendlyApiError(error, "Trash could not load."))));
    const trashClear = byId("trash-clear");
    if (trashClear) trashClear.addEventListener("click", clearTrash);
    const searchForm = byId("library-search-form");
    if (searchForm) searchForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("library-error", "");
      const query = byId("library-query") ? byId("library-query").value.trim() : "";
      if (!query) {
        setError("library-error", "Type a word or question to search.");
        return;
      }
      state.libraryQuery = query;
      const container = byId("library-results");
      if (container) {
        clearNode(container);
        container.appendChild(make("p", { className: "empty-note", text: "Searching local library…" }));
      }
      try {
        const data = await request("/api/library/search", {
          method: "POST",
          body: { query, limit: 10 },
          timeout: 60000
        });
        const results = Array.isArray(data) ? data : Array.isArray(data.results) ? data.results : [];
        if (container) {
          clearNode(container);
          if (!results.length) renderListEmpty(container, "No local matches. Try other words or add references.");
          results.forEach((item) => {
            const path = typeof item === "string" ? item.split(" (")[0].split(":")[0] : String(item.path || "");
            const title = typeof item === "string" ? item : item.title || item.path || "Result";
            const detail = typeof item === "string" ? (item === path ? "" : item) : item.snippet || item.detail || "";
            container.appendChild(
              make("div", { className: "list-item" }, [
                make("div", { className: "item-main" }, [make("strong", { text: title }), make("span", { className: "item-detail", text: detail })]),
                make("div", { className: "item-actions" }, [
                  make("button", {
                    type: "button",
                    className: "button small secondary",
                    text: "Open",
                    disabled: !path,
                    on: { click: () => openLibraryFile(path) }
                  })
                ])
              ])
            );
          });
        }
      } catch (error) {
        if (container) clearNode(container);
        setError("library-error", friendlyApiError(error, "The library search failed."));
      }
    });
    const noteFilter = byId("library-note-filter");
    if (noteFilter) {
      const applyNoteFilter = () => {
        state.libraryNoteFilter = String(noteFilter.value || "");
        renderLibraryNotes(state.library || {});
      };
      noteFilter.addEventListener("input", applyNoteFilter);
      noteFilter.addEventListener("change", applyNoteFilter);
    }
    const noteForm = byId("library-note-form");
    if (noteForm) noteForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("library-error", "");
      setText("library-note-note", "");
      const title = byId("library-note-title") ? byId("library-note-title").value.trim() : "";
      const text = byId("library-note-text") ? byId("library-note-text").value : "";
      const tags = splitTags(byId("library-note-tags") ? byId("library-note-tags").value : "");
      if (!title || !text.trim()) {
        setError("library-error", "Enter a title and some text for the note.");
        return;
      }
      const editingPath = String(state.libraryEditingPath || "");
      const overwrite = Boolean(byId("library-note-overwrite") && byId("library-note-overwrite").checked);
      if (!editingPath && overwrite && !window.confirm("Replace the existing note “" + title + "”?")) return;
      const button = noteForm.querySelector("button[type=submit]");
      const idleLabel = editingPath ? "Update note" : "Save note";
      setBusy(button, true, "Saving…", idleLabel);
      let undoInfo = null;
      try {
        if (editingPath) {
          const body = { path: editingPath, title, text, tags };
          if (state.libraryNoteVersion) body.expected_version = state.libraryNoteVersion;
          const saved = await request("/api/library/notes/update", {
            method: "POST",
            body,
            timeout: 30000
          });
          const savedNote = saved && saved.note ? saved.note : saved || {};
          setText("library-note-note", "Updated local note “" + title + "”." + (saved && saved.undo_available ? " You can undo this edit once." : ""));
          if (saved && saved.undo_available) {
            undoInfo = {
              path: String(savedNote.path || editingPath),
              version: String(savedNote.version || ""),
              note: "Last edit can be undone once" + (savedNote.title ? ": back to the previous version of “" + String(savedNote.title) + "”" : "") + "."
            };
          }
        } else {
          await request("/api/library/save", {
            method: "POST",
            body: { title, text, overwrite, tags },
            timeout: 30000
          });
          setText("library-note-note", "Saved locally as “" + title + "”.");
        }
        await clearNoteDraft(editingPath);
        resetLibraryNoteForm();
        if (undoInfo) showNoteUndo(undoInfo.path, undoInfo.version, undoInfo.note);
        await loadLibrary();
      } catch (error) {
        const status = Number(error && error.status);
        const message = friendlyApiError(error, "The note could not be saved.");
        if (editingPath && (status === 409 || /changed since it was opened/i.test(String(message)))) {
          const conflict = byId("library-note-conflict");
          const conflictActions = byId("library-note-conflict-actions");
          if (conflict) {
            conflict.hidden = false;
            conflict.textContent = "This note changed since you opened it. Your edits are still in the form. Reload the latest note before saving again.";
          }
          if (conflictActions) conflictActions.hidden = false;
          setText("library-note-note", "Conflict: the note changed on another edit. Reload the latest note to continue.");
        } else {
          setError("library-error", message);
        }
      } finally {
        setBusy(button, false, "Saving…", editingPath ? "Update note" : "Save note");
      }
    });
    const noteCancel = byId("library-note-cancel");
    if (noteCancel) noteCancel.addEventListener("click", () => {
      resetLibraryNoteForm();
      setText("library-note-note", "Edit cancelled.");
    });
    ["library-note-title", "library-note-tags", "library-note-text"].forEach((id) => {
      const field = byId(id);
      if (field) field.addEventListener("input", scheduleNoteDraftSave);
    });
    const noteUndo = byId("library-note-undo");
    if (noteUndo) noteUndo.addEventListener("click", undoLibraryNote);
    const restoreDraft = byId("library-note-restore-draft");
    if (restoreDraft) restoreDraft.addEventListener("click", async () => {
      const path = String(state.libraryEditingPath || "");
      const draft = await fetchNoteDraft(path);
      if (!draft || typeof draft.text !== "string") {
        setText("library-note-draft-note", "No saved draft was found.");
        return;
      }
      if (byId("library-note-title")) byId("library-note-title").value = String(draft.title || "");
      const tags = Array.isArray(draft.tags) ? draft.tags.join(", ") : String(draft.tags || "");
      if (byId("library-note-tags")) byId("library-note-tags").value = tags;
      if (byId("library-note-text")) byId("library-note-text").value = String(draft.text || "");
      setText("library-note-draft-note", "Draft restored into the form.");
      setText("library-note-note", "Draft restored from disk. Save to keep it.");
      const actions = byId("library-note-draft-actions");
      if (actions) actions.hidden = true;
    });
    const discardDraft = byId("library-note-discard-draft");
    if (discardDraft) discardDraft.addEventListener("click", async () => {
      await clearNoteDraft(String(state.libraryEditingPath || ""));
      setText("library-note-draft-note", "Draft discarded.");
    });
    const reloadNote = byId("library-note-reload");
    if (reloadNote) reloadNote.addEventListener("click", async () => {
      const path = String(state.libraryEditingPath || "");
      const title = byId("library-note-title") ? byId("library-note-title").value.trim() : "";
      if (!path) return;
      const keepDraft = currentNoteDraft();
      try {
        await writeNoteDraft(path, keepDraft);
        await openLibraryNoteForEdit({ path, title });
        refreshNoteDraftPrompt();
        const draftNote = byId("library-note-draft-note");
        if (draftNote && keepDraft.text) draftNote.textContent = "Latest note loaded. Your unsaved edits are still saved as a draft on disk; restore them if needed.";
        const actions = byId("library-note-draft-actions");
        if (actions) actions.hidden = false;
      } catch (error) {
        setError("library-error", friendlyApiError(error, "The latest note could not be loaded."));
      }
    });
    const importForm = byId("library-manual-import-form");
    if (importForm) importForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("library-error", "");
      setText("library-manual-note", "");
      const path = byId("library-manual-path") ? byId("library-manual-path").value.trim() : "";
      const title = byId("library-manual-title") ? byId("library-manual-title").value.trim() : "";
      if (!path) {
        setError("library-error", "Enter the full path of a local file to import.");
        return;
      }
      const submit = importForm.querySelector("button[type=submit]");
      setBusy(submit, true, "Importing…", "Import manual");
      try {
        const body = title ? { path, title } : { path };
        const data = await request("/api/library/import", { method: "POST", body, timeout: 120000 });
        const importedTitle = data.manual && data.manual.title ? data.manual.title : (title || path);
        setText("library-manual-note", "Imported “" + String(importedTitle) + "”.");
        if (byId("library-manual-path")) byId("library-manual-path").value = "";
        if (byId("library-manual-title")) byId("library-manual-title").value = "";
        await loadLibrary();
      } catch (error) {
        setError("library-error", friendlyApiError(error, "The manual could not be imported."));
      } finally {
        setBusy(submit, false, "Importing…", "Import manual");
      }
    });
    const batchForm = byId("library-manual-batch-form");
    if (batchForm) batchForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("library-error", "");
      setText("library-manual-batch-note", "");
      setError("library-manual-batch-error", "");
      const raw = byId("library-manual-batch-paths") ? byId("library-manual-batch-paths").value : "";
      const paths = String(raw || "").split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
      if (!paths.length) {
        setError("library-manual-batch-error", "Enter at least one local file or folder path to import.");
        return;
      }
      const submit = batchForm.querySelector("button[type=submit]");
      setBusy(submit, true, "Importing batch…", "Import batch");
      setText("library-manual-batch-note", "Importing " + paths.length + " path(s). Large folders may take a moment…");
      try {
        const data = await request("/api/library/manuals/import-batch", {
          method: "POST",
          body: { paths },
          timeout: 300000
        });
        const imported = Array.isArray(data.imported) ? data.imported : [];
        const errors = Array.isArray(data.errors) ? data.errors : [];
        const lines = [];
        if (imported.length) lines.push("Imported " + imported.length + " item(s).");
        errors.slice(0, 5).forEach((item) => {
          lines.push("Failed: " + String((item && (item.path || item.source)) || "path") + " — " + String((item && (item.error || item.message)) || "could not import"));
        });
        if (errors.length > 5) lines.push("…and " + (errors.length - 5) + " more error(s).");
        setText("library-manual-batch-note", lines.join(" ") || "Batch import finished.");
        if (errors.length) setError("library-manual-batch-error", errors.length + " path(s) could not be imported. Other files were kept.");
        if (imported.length && byId("library-manual-batch-paths")) byId("library-manual-batch-paths").value = "";
        if (imported.length) await loadLibrary();
      } catch (error) {
        setText("library-manual-batch-note", "");
        setError("library-manual-batch-error", friendlyApiError(error, "The batch import failed."));
      } finally {
        setBusy(submit, false, "Importing batch…", "Import batch");
      }
    });
    const manualSearchForm = byId("library-manual-search-form");
    if (manualSearchForm) manualSearchForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("library-error", "");
      const query = byId("library-manual-query") ? byId("library-manual-query").value.trim() : "";
      const box = byId("library-manual-results");
      if (!query) {
        setError("library-error", "Type words to find in your manuals.");
        return;
      }
      state.libraryManualQuery = query;
      const submit = manualSearchForm.querySelector("button[type=submit]");
      setBusy(submit, true, "Searching…", "Search my manuals");
      try {
        const data = await request("/api/library/manuals/search", { method: "POST", body: { query, limit: 10 }, timeout: 60000 });
        const results = Array.isArray(data.results) ? data.results : [];
        if (box) {
          clearNode(box);
          if (!results.length) box.appendChild(make("p", { className: "empty-note", text: "No matches in your imported manuals." }));
          results.forEach((hit) => {
            const hitTitle = String(hit.title || "Manual");
            const citation = String(hit.citation || "");
            const snippet = String(hit.snippet || "");
            box.appendChild(
              make("div", { className: "list-item" }, [
                make("div", { className: "item-main" }, [
                  make("strong", { text: hitTitle + (citation ? " · " + citation : "") }),
                  make("span", { className: "item-detail", text: snippet })
                ]),
                make("div", { className: "item-actions" }, [
                  make("button", {
                    type: "button",
                    className: "button small secondary",
                    text: "Read",
                    disabled: !hit.id,
                    on: { click: () => openManual(String(hit.id || ""), hitTitle) }
                  })
                ])
              ])
            );
          });
        }
        setText("library-manual-note", results.length + " match(es) in your manuals.");
      } catch (error) {
        setError("library-error", friendlyApiError(error, "The manual search failed."));
      } finally {
        setBusy(submit, false, "Searching…", "Search my manuals");
      }
    });
  };
