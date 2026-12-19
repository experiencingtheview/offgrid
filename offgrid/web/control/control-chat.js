/* OffGrid Command Center: chat guide, threads, memory and cancel. */
"use strict";

  /* ---------------------------------------------------------------- */
  /* Main page: chat with the adaptive guide                         */
  /* ---------------------------------------------------------------- */

  const CHAT_SUGGESTIONS = [
    "What should I learn next?",
    "Explain my current project in simple steps.",
    "Suggest a game that fits how I like to learn."
  ];

  const goalLabel = (goal) => {
    const id = String(goal || "").trim();
    return id.toLowerCase() === "offgrid_living" ? "off-grid living" : id.replace(/_/g, " ");
  };

  const personalityStyleLabel = (style) => {
    const id = String(style || "mixed");
    return ({ mixed: "Mixed guide", story: "Story guide", puzzle: "Puzzle coach", "hands-on": "Hands-on coach", code: "Code mentor" })[id] || "OffGrid Guide";
  };

  const renderHomeSuggestions = (plan, recommendation) => {
    const box = byId("chat-suggestions");
    if (!box) return;
    clearNode(box);
    const prompts = CHAT_SUGGESTIONS.slice();
    const top = Array.isArray(plan) && plan.length ? plan[0] : null;
    const suggestionTopic = recommendation && recommendation.title ? recommendation : top;
    if (suggestionTopic && suggestionTopic.title) {
      prompts.splice(1, 0, "Start a game lesson for " + String(suggestionTopic.title) + ".");
    }
    prompts.slice(0, 3).forEach((prompt) => {
      box.appendChild(
        make("button", {
          type: "button",
          className: "suggestion-button",
          text: prompt,
          on: {
            click: () => {
              const input = byId("home-chat-input");
              if (input) {
                input.value = prompt;
                if (input.focus) input.focus();
              }
            }
          }
        })
      );
    });
  };

  const renderHomePersonality = (personality) => {
    const info = personality && typeof personality === "object" ? personality : null;
    if (!info) return;
    state.homePersonality = info;
    const style = String(info.style || "mixed");
    const experience = String(info.experience || "beginner");
    const correct = Number(info.correct_games || 0);
    const missed = Number(info.wrong_games || 0);
    setText("chat-voice-chip", personalityStyleLabel(style));
    let summary = personalityStyleLabel(style) + " · " + experience;
    if (Number.isFinite(correct) && Number.isFinite(missed) && correct + missed > 0) {
      summary += " · game results: " + correct + " correct, " + missed + " missed";
    }
    setText("chat-personality-summary", summary);
    const traits = Array.isArray(info.traits) ? info.traits : [];
    const detail = traits.length
      ? traits.join(". ") + "."
      : "Finish games and lessons to tailor the guide voice.";
    setText("chat-personality-detail", detail);
  };

  const renderHomeRecommendation = (recommendation) => {
    const card = byId("home-next-game-card");
    if (!card) return;
    const rec = recommendation && typeof recommendation === "object" ? recommendation : null;
    if (!rec || !rec.topic_id) {
      state.recommendation = null;
      card.hidden = true;
      return;
    }
    state.recommendation = rec;
    setText("home-next-game-title", String(rec.title || rec.topic_id || "Next game"));
    setText("home-next-game-reason", String(rec.reason || "A short game lesson picked from your progress."));
    const templateName = String(rec.template_title || rec.template_id || "").replace(/-/g, " ");
    setText("home-next-game-template", templateName ? "Template: " + templateName : "");
    const gameList = Array.isArray(rec.games) ? rec.games.map((game) => String(game)).filter(Boolean) : [];
    setText("home-next-game-games", gameList.length ? "Games: " + gameList.join(", ") : "");
    card.hidden = false;
  };

  const activeLessonSummary = (active) => {
    if (!active || typeof active !== "object") return null;
    if (active.completed === true) return null;
    const lesson = active.lesson && typeof active.lesson === "object" ? active.lesson : active;
    const title = String(active.title || lesson.title || active.topic_title || active.topic_id || "Lesson in progress");
    const steps = Array.isArray(lesson.steps) ? lesson.steps.length : 0;
    const total = Number(active.total_steps || lesson.total_steps || (steps ? steps + (lesson.final_challenge ? 1 : 0) : 0));
    const answers = active.answers && typeof active.answers === "object" ? active.answers : {};
    let done = Number(active.step_index !== undefined ? active.step_index : active.current_step !== undefined ? active.current_step : 0);
    if (!Number.isFinite(done) || done < 0) done = 0;
    if (!active.step_index && !active.current_step && Object.keys(answers).length) {
      let next = 0;
      const max = total || Object.keys(answers).length + 1;
      while (next < max && answers[String(next)] && answers[String(next)].correct) next += 1;
      done = next;
    }
    const shownStep = Math.min(done + 1, total || done + 1);
    const detail = [
      String(active.domain || lesson.domain || "").replace(/_/g, " "),
      total ? "Next checkpoint " + shownStep + " of " + total : "Lesson in progress"
    ].filter(Boolean).join(" · ");
    return { title, detail, lessonId: String(active.lesson_id || lesson.lesson_id || "") };
  };

  const renderResumeCard = (active) => {
    const card = byId("home-resume-card");
    if (!card) return;
    const summary = activeLessonSummary(active);
    if (!summary) {
      card.hidden = true;
      return;
    }
    setText("home-resume-title", summary.title);
    setText("home-resume-detail", summary.detail);
    card.hidden = false;
  };

  const resumeActiveLesson = async () => {
    setError("lesson-error", "");
    setActiveView("learn");
    syncHash("learn", true);
    focusViewTitle();
    try {
      await loadLearning();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "Learning data could not load."));
      return;
    }
    if (!state.lesson) {
      toast("No lesson is in progress. Pick a topic in Learn.", false);
      return;
    }
    const card = document.querySelector(".lesson-card");
    if (card && typeof card.scrollIntoView === "function") {
      try { card.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (ignored) { /* ignore */ }
    }
  };

  const chatThreadList = () => (Array.isArray(state.chatThreads) ? state.chatThreads : []);

  const applyChatThreads = (data) => {
    if (!data || typeof data !== "object") return;
    if (Array.isArray(data.threads)) state.chatThreads = data.threads.slice();
    if (typeof data.active_id === "string" && data.active_id) state.activeThreadId = data.active_id;
    if (typeof data.thread_id === "string" && data.thread_id) state.activeThreadId = data.thread_id;
    renderChatThreads();
  };

  const renderChatThreads = () => {
    const box = byId("chat-thread-list");
    const threads = chatThreadList();
    const filter = String(state.chatThreadFilter || "").trim().toLowerCase();
    const shown = filter
      ? threads.filter((thread) => [thread.title || "", thread.preview || ""].join(" ").toLowerCase().includes(filter))
      : threads;
    setText("chat-thread-count", threads.length ? "(" + threads.length + ")" : "");
    if (!box) return;
    clearNode(box);
    if (!threads.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No saved chats yet. Start a new chat to keep separate conversations." }));
      return;
    }
    if (!shown.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No saved chats match that filter." }));
      return;
    }
    shown.forEach((thread) => {
      const id = String(thread.id || "");
      if (!id) return;
      const active = id === String(state.activeThreadId || "");
      const title = String(thread.title || "Untitled chat");
      const detail = [
        Number(thread.message_count || 0) + " message" + (Number(thread.message_count || 0) === 1 ? "" : "s"),
        thread.updated_at ? formatTime(thread.updated_at) : ""
      ].filter(Boolean).join(" · ");
      box.appendChild(
        make("button", {
          type: "button",
          className: "chat-thread-button" + (active ? " active" : ""),
          "aria-current": active ? "true" : "false",
          dataset: { threadId: id },
          on: { click: () => selectChatThread(id) }
        }, [
          make("strong", { text: title }),
          make("span", { className: "item-detail", text: detail })
        ])
      );
    });
  };

  const refreshChatThreads = async () => {
    try {
      const data = await request("/api/chat/threads");
      if (data && Array.isArray(data.threads)) {
        state.chatThreads = data.threads.slice();
        if (data.active_id) state.activeThreadId = String(data.active_id);
        renderChatThreads();
      }
    } catch (ignored) {
      /* Thread list is optional when only one chat exists. */
    }
  };

  const selectChatThread = async (id) => {
    if (!id || state.chatBusy) {
      if (state.chatBusy) setError("home-chat-error", "Wait for the current reply, then switch chats.");
      return;
    }
    setError("home-chat-error", "");
    setText("home-chat-note", "");
    try {
      const data = await request("/api/chat/threads/select", { method: "POST", body: { id }, timeout: 30000 });
      applyChatThreads(data);
      let messages = data && Array.isArray(data.messages) ? data.messages : null;
      if (messages === null) {
        const history = await request("/api/chat/history");
        applyChatThreads(history);
        messages = history && Array.isArray(history.messages) ? history.messages : [];
      }
      state.chatMessages = chatMessagesFrom(messages);
      renderHomeChat();
      renderChatThreads();
    } catch (error) {
      setError("home-chat-error", friendlyApiError(error, "That chat could not be opened."));
    }
  };

  const newChatThread = async () => {
    if (state.chatBusy) {
      setError("home-chat-error", "Wait for the current reply, then start a new chat.");
      return;
    }
    setError("home-chat-error", "");
    setText("home-chat-note", "");
    try {
      const data = await request("/api/chat/threads/new", { method: "POST", body: {}, timeout: 30000 });
      state.chatMessages = [];
      applyChatThreads(data);
      renderHomeChat();
      renderChatThreads();
      setText("home-chat-note", "New chat started.");
      const input = byId("home-chat-input");
      if (input && typeof input.focus === "function") input.focus();
    } catch (error) {
      setError("home-chat-error", friendlyApiError(error, "A new chat could not be started."));
    }
  };

  const renameChatThread = async () => {
    const id = String(state.activeThreadId || "");
    if (!id) {
      setError("home-chat-error", "Open a saved chat before renaming it.");
      return;
    }
    const current = chatThreadList().find((thread) => String(thread.id) === id);
    const title = askPrompt("Rename this chat", current && current.title ? current.title : "");
    if (title === null) return;
    const clean = title.trim().slice(0, 80);
    if (!clean) {
      setError("home-chat-error", "Enter a chat title first.");
      return;
    }
    setError("home-chat-error", "");
    try {
      const data = await request("/api/chat/threads/rename", { method: "POST", body: { id, title: clean }, timeout: 30000 });
      applyChatThreads(data);
      setText("home-chat-note", "Chat renamed.");
    } catch (error) {
      setError("home-chat-error", friendlyApiError(error, "The chat could not be renamed."));
    }
  };

  const deleteChatThread = async () => {
    const id = String(state.activeThreadId || "");
    if (!id) return;
    if (state.chatBusy) {
      setError("home-chat-error", "Wait for the current reply, then delete a chat.");
      return;
    }
    const active = chatThreadList().find((thread) => String(thread.id) === id);
    if (!window.confirm("Delete saved chat “" + String((active && active.title) || "this chat") + "”? You can restore it from Recently deleted in Library.")) return;
    setError("home-chat-error", "");
    try {
      const data = await request("/api/chat/threads/delete", { method: "POST", body: { id }, timeout: 30000 });
      applyChatThreads(data);
      let messages = data && Array.isArray(data.messages) ? data.messages : null;
      if (messages === null) {
        const history = await request("/api/chat/history");
        applyChatThreads(history);
        messages = history && Array.isArray(history.messages) ? history.messages : [];
      }
      state.chatMessages = chatMessagesFrom(messages);
      renderHomeChat();
      renderChatThreads();
      const trashed = data && data.trash ? data.trash : null;
      setText("home-chat-note", trashed ? "Chat moved to the trash." : "Chat deleted.");
      if (trashed) {
        toast("Chat moved to the trash.", false, {
          label: "Undo",
          onClick: () => restoreTrashById(trashed)
        });
      }
    } catch (error) {
      setError("home-chat-error", friendlyApiError(error, "The chat could not be deleted."));
    }
  };

  const exportChatMarkdown = () => {
    if (!state.chatMessages.length) {
      setError("home-chat-error", "There are no messages to export yet.");
      return;
    }
    const active = chatThreadList().find((thread) => String(thread.id) === String(state.activeThreadId || ""));
    const lines = ["# " + String((active && active.title) || "OffGrid chat"), "", "Saved locally: " + formatTime(new Date()), ""];
    state.chatMessages.forEach((entry) => {
      lines.push("## " + (entry.role === "user" ? "You" : "OffGrid Guide"), "");
      lines.push(String(entry.content || ""), "");
      if (entry.meta) lines.push("_" + String(entry.meta) + "_", "");
    });
    if (downloadTextFile("offgrid-chat-" + dateStamp() + ".md", lines.join("\n"), "text/markdown")) {
      setText("home-chat-note", "Chat exported as Markdown.");
      setError("home-chat-error", "");
    }
  };

  const renderHomeChat = () => {
    const box = byId("chat-messages");
    if (!box) return;
    clearNode(box);
    if (!state.chatMessages.length) {
      box.appendChild(make("article", { className: "chat-message assistant" }, [
        make("span", { className: "chat-role", text: "OffGrid Guide" }),
        make("p", { text: "Hello. I am your local OffGrid Guide. Ask me about a project or a lesson. I will match your style, goals and favorite games." })
      ]));
      return;
    }
    state.chatMessages.forEach((entry) => {
      const node = make("article", { className: "chat-message " + (entry.role === "user" ? "user" : "assistant") }, [
        make("span", { className: "chat-role", text: entry.role === "user" ? "You" : "OffGrid Guide" })
      ]);
      node.appendChild(make("p", { text: String(entry.content || "") }));
      if (entry.meta) node.appendChild(make("span", { className: "chat-meta", text: String(entry.meta) }));
      box.appendChild(node);
    });
    if (box.scrollHeight !== undefined) box.scrollTop = box.scrollHeight;
  };

  const renderChatMemory = (memory) => {
    const info = memory && typeof memory === "object" ? memory : null;
    const progress = byId("chat-memory-progress");
    if (!info) {
      const count = state.chatMessages.length;
      const chars = state.chatMessages.reduce((sum, entry) => sum + String(entry.content || "").length, 0);
      setText("chat-memory-label", count + " of 20 messages");
      setText("chat-memory-detail", chars + " of 4,000 saved characters kept in this local chat.");
      if (progress) {
        progress.max = 100;
        progress.value = Math.max(count ? Math.round(count / 20 * 100) : 0, chars ? Math.round(chars / 4000 * 100) : 0);
      }
      return;
    }
    state.chatMemory = info;
    const maxMessages = Number(info.max_messages || 20);
    const maxChars = Number(info.max_chars || 4000);
    const usedMessages = Number(info.messages || 0);
    const usedChars = Number(info.chars || 0);
    const percent = Number.isFinite(Number(info.percent)) ? Number(info.percent) : 0;
    setText("chat-memory-label", usedMessages + " of " + maxMessages + " messages");
    setText("chat-memory-detail", usedChars + " of " + maxChars + " saved characters. Older messages drop off first.");
    if (progress) {
      progress.max = 100;
      progress.value = Math.max(0, Math.min(100, percent));
    }
  };

  const setChatBusyUi = (busy) => {
    const submit = byId("home-chat-send");
    const stop = byId("home-chat-stop");
    const retry = byId("home-chat-retry");
    const edit = byId("home-chat-edit-last");
    setBusy(submit, busy, "Thinking…", "Send message");
    if (stop) stop.hidden = !busy;
    if (retry) retry.disabled = Boolean(busy);
    if (edit) edit.disabled = Boolean(busy);
  };

  const newChatRequestId = () => "chat-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);

  const runChatReply = async (replaceHistory, restoreOnError) => {
    if (state.chatBusy) return;
    state.chatBusy = true;
    const submit = byId("home-chat-send");
    const stop = byId("home-chat-stop");
    setChatBusyUi(true);
    setText("home-chat-note", "Starting the embedded model only if needed…");
    const controller = new AbortController();
    state.chatAbort = controller;
    const requestId = newChatRequestId();
    state.chatRequestId = requestId;
    const history = state.chatMessages.slice(-12).map((entry) => ({ role: entry.role, content: entry.content }));
    try {
      const data = await request("/api/model/chat", {
        method: "POST",
        body: { messages: history, save_history: !replaceHistory, request_id: requestId },
        timeout: 300000,
        signal: controller.signal
      });
      const content = String((data && data.content) || "").trim() || "The local model returned an empty reply.";
      const source = chatSourceLabel((data && data.source) || (data && data.routing && data.routing.source));
      state.chatMessages.push({ role: "assistant", content, meta: source ? "Reply from " + source : "" });
      if (data && data.personality) renderHomePersonality(data.personality);
      setError("home-chat-error", "");
      setText("home-chat-note", source ? "Reply from " + source + "." : "Reply from the local model.");
      renderHomeChat();
      renderChatMemory(data && data.memory ? data.memory : null);
      if (replaceHistory) {
        try {
          const saved = await request("/api/chat/threads/replace", {
            method: "POST",
            body: { messages: state.chatMessages.slice(-40).map((entry) => ({ role: entry.role, content: entry.content })) },
            timeout: 30000
          });
          if (saved && saved.memory) renderChatMemory(saved.memory);
        } catch (ignored) { /* the reply is still visible in this page */ }
      }
      await refreshChatThreads();
    } catch (error) {
      const wasCancelled = Boolean(
        (error && error.name === "AbortError") ||
        (error && error.data && error.data.cancelled) ||
        (error && /cancelled/i.test(String(error.message || "")))
      );
      if (wasCancelled) {
        setText("home-chat-note", "Reply stopped. The model request was cancelled.");
        setError("home-chat-error", "");
      } else {
        setText("home-chat-note", "");
        setError("home-chat-error", friendlyApiError(error, "The local model could not answer. Check System & Model."));
      }
      if (restoreOnError) {
        state.chatMessages = restoreOnError.slice();
        renderChatMemory(null);
      } else if (!replaceHistory) {
        // Stop or failure on a normal send: replace the saved thread with the
        // visible user message so a late server save cannot revive a stopped reply.
        try {
          const saved = await request("/api/chat/threads/replace", {
            method: "POST",
            body: { messages: state.chatMessages.slice(-40).map((entry) => ({ role: entry.role, content: entry.content })) },
            timeout: 30000
          });
          if (saved && saved.memory) renderChatMemory(saved.memory);
        } catch (ignored) { /* the page still shows the stopped turn */ }
        await refreshChatThreads();
      }
      renderHomeChat();
    } finally {
      state.chatBusy = false;
      state.chatAbort = null;
      state.chatRequestId = "";
      setChatBusyUi(false);
      if (stop) stop.hidden = true;
      if (submit) setBusy(submit, false, "Thinking…", "Send message");
    }
  };

  const sendHomeChat = async (event) => {
    if (event && event.preventDefault) event.preventDefault();
    if (state.chatBusy) return;
    setError("home-chat-error", "");
    setText("home-chat-note", "");
    const input = byId("home-chat-input");
    const text = input ? String(input.value || "").trim() : "";
    if (!text) {
      setError("home-chat-error", "Type a message first.");
      return;
    }
    state.chatMessages.push({ role: "user", content: text });
    if (input) input.value = "";
    renderHomeChat();
    renderChatMemory(null);
    await runChatReply(false);
  };

  const stopHomeChat = () => {
    if (!state.chatBusy || !state.chatAbort) {
      setText("home-chat-note", "No reply is running.");
      return;
    }
    const requestId = String(state.chatRequestId || "");
    try { state.chatAbort.abort(); } catch (ignored) { /* ignore */ }
    if (requestId) {
      request("/api/model/chat/cancel", {
        method: "POST",
        body: { request_id: requestId },
        timeout: 10000
      }).catch(() => { /* the client abort already stopped the reply */ });
    }
    setText("home-chat-note", "Stopping the local reply and cancelling the model request…");
    setError("home-chat-error", "");
  };

  const lastUserIndex = () => {
    for (let index = state.chatMessages.length - 1; index >= 0; index -= 1) {
      if (state.chatMessages[index].role === "user") return index;
    }
    return -1;
  };

  const retryLastReply = async () => {
    if (state.chatBusy) {
      setError("home-chat-error", "Wait for the current reply, then retry.");
      return;
    }
    const index = lastUserIndex();
    if (index < 0) {
      setError("home-chat-error", "Send a message before retrying a reply.");
      return;
    }
    const previous = state.chatMessages.slice();
    state.chatMessages = state.chatMessages.slice(0, index + 1);
    setError("home-chat-error", "");
    renderHomeChat();
    await runChatReply(true, previous);
  };

  const editLastMessage = async () => {
    if (state.chatBusy) {
      setError("home-chat-error", "Wait for the current reply, then edit.");
      return;
    }
    const index = lastUserIndex();
    if (index < 0) {
      setError("home-chat-error", "Send a message before editing it.");
      return;
    }
    const current = String(state.chatMessages[index].content || "");
    const reply = window.prompt("Edit your last message", current);
    if (reply === null || reply === undefined) return;
    const text = String(reply).trim();
    if (!text) {
      setError("home-chat-error", "The edited message cannot be empty.");
      return;
    }
    const previous = state.chatMessages.slice();
    state.chatMessages = state.chatMessages.slice(0, index + 1);
    state.chatMessages[index] = { role: "user", content: text };
    setError("home-chat-error", "");
    renderHomeChat();
    await runChatReply(true, previous);
  };

  const clearSavedChat = async () => {
    if (state.chatBusy) {
      setError("home-chat-error", "Wait for the current reply, then clear the chat.");
      return;
    }
    if (!window.confirm("Clear all messages in the active chat? This cannot be undone.")) return;
    state.chatMessages = [];
    setError("home-chat-error", "");
    setText("home-chat-note", "");
    renderHomeChat();
    try {
      const data = await request("/api/chat/clear", { method: "POST", body: {}, timeout: 30000 });
      const activeId = String(state.activeThreadId || "");
      if (activeId) {
        state.chatThreads = chatThreadList().map((thread) => String(thread.id) === activeId ? { ...thread, message_count: 0, preview: "" } : thread);
      }
      if (data && Array.isArray(data.threads)) applyChatThreads(data);
      renderChatThreads();
    } catch (error) {
      setText("home-chat-note", "Chat cleared here, but saved history could not be cleared.");
    }
  };

  const chatMessagesFrom = (raw) => (Array.isArray(raw) ? raw : [])
    .filter((entry) => entry && (entry.role === "user" || entry.role === "assistant") && String(entry.content || "").trim())
    .slice(-20)
    .map((entry) => ({
      role: entry.role,
      content: String(entry.content),
      meta: entry.at ? formatTime(entry.at) : ""
    }));

  const loadChatHistory = async () => {
    try {
      const data = await request("/api/chat/history");
      if (data && typeof data === "object") {
        if (Array.isArray(data.threads)) state.chatThreads = data.threads.slice();
        if (data.active_id) state.activeThreadId = String(data.active_id);
        if (data.thread_id && !state.activeThreadId) state.activeThreadId = String(data.thread_id);
        if (data.memory) renderChatMemory(data.memory);
        const saved = chatMessagesFrom(data.messages);
        if (saved.length && !state.chatMessages.length && !state.chatBusy) {
          state.chatMessages = saved;
        }
      }
      if (!state.chatMemory) renderChatMemory(null);
      if (!Array.isArray(state.chatThreads) || !state.chatThreads.length) {
        await refreshChatThreads();
      }
    } catch (ignored) {
      /* The chat still works when saved history is not available. */
    }
    renderChatThreads();
    renderHomeChat();
  };

  const startRecommendedGame = async () => {
    if (state.startGameBusy) return;
    setError("lesson-error", "");
    const rec = state.recommendation;
    if (!rec || !rec.topic_id) {
      toast("No next game yet. Pick a topic in Learn.", true);
      return;
    }
    state.startGameBusy = true;
    const startButton = byId("home-start-game");
    setBusy(startButton, true, "Starting…", "Start game lesson");
    try {
      setActiveView("learn");
      syncHash("learn", true);
      const templateSelect = byId("learn-game-template");
      if (templateSelect && rec.template_id) {
        const options = Array.from(templateSelect.options || []);
        if (options.some((option) => String(option.value) === String(rec.template_id))) {
          templateSelect.value = String(rec.template_id);
        }
      }
      await startLesson(rec.topic_id, { gameTemplate: rec.template_id });
      const errorNode = byId("lesson-error");
      if (state.lesson && (!errorNode || errorNode.hidden)) loadLearning().catch(() => {});
    } catch (error) {
      const message = friendlyApiError(error, "The next game could not start.");
      setError("lesson-error", message);
      toast(message, true);
    } finally {
      state.startGameBusy = false;
      setBusy(startButton, false, "Starting…", "Start game lesson");
    }
  };

  const applyPracticeSession = (data) => {
    const session = extractSession(data);
    if (!session) throw new Error("The practice drill returned no lesson.");
    setActiveView("learn");
    syncHash("learn", true);
    state.lesson = session.lesson;
    state.stepIndex = 0;
    state.advanceReady = null;
    state.lessonComplete = false;
    state.lastAnswer = null;
    if (session.progress) updateLearnStats(progressFrom(session.progress));
    const focusText = practiceFocusText(data, session);
    setText("learn-practice-note", focusText);
    renderLesson();
    const card = document.querySelector(".lesson-card");
    if (card && card.scrollIntoView) card.scrollIntoView({ behavior: "smooth", block: "start" });
    loadLearning().catch(() => {});
    return { session, focusText };
  };

  const practiceWeakGames = async () => {
    if (state.practiceBusy) return;
    state.practiceBusy = true;
    setError("lesson-error", "");
    setText("learn-practice-note", "");
    const homeButton = byId("home-practice-weak");
    const learnButton = byId("learn-practice-weak");
    setBusy(homeButton, true, "Building drill…", "Practice weak spots");
    setBusy(learnButton, true, "Building drill…", "Practice weak games");
    try {
      const data = await request("/api/learning/practice", { method: "POST", body: {}, timeout: 300000 });
      applyPracticeSession(data);
    } catch (error) {
      const message = friendlyApiError(error, "The practice drill could not start.");
      setError("lesson-error", message);
      setActiveView("learn");
      toast(message, true);
    } finally {
      state.practiceBusy = false;
      setBusy(homeButton, false, "Building drill…", "Practice weak spots");
      setBusy(learnButton, false, "Building drill…", "Practice weak games");
    }
  };

  const startPracticeDrill = async () => {
    if (state.practiceBusy) return;
    state.practiceBusy = true;
    setError("lesson-error", "");
    const button = byId("learn-practice-start");
    setBusy(button, true, "Building practice…", "Start practice");
    setText("learn-practice-note", "Building a practice drill…");
    try {
      const length = Number(byId("learn-practice-length") ? byId("learn-practice-length").value : 4);
      const limit = [2, 4, 6].includes(length) ? length : 4;
      const topicId = byId("learn-practice-topic") ? String(byId("learn-practice-topic").value || "") : "";
      const gameType = byId("learn-practice-game") ? String(byId("learn-practice-game").value || "") : "";
      const body = { limit };
      if (topicId) body.topic_id = topicId;
      if (gameType) body.game_type = gameType;
      const data = await request("/api/learning/practice", { method: "POST", body, timeout: 300000 });
      applyPracticeSession(data);
    } catch (error) {
      const message = friendlyApiError(error, "The practice drill could not start.");
      setText("learn-practice-note", "");
      setError("lesson-error", message);
      toast(message, true);
    } finally {
      state.practiceBusy = false;
      setBusy(button, false, "Building practice…", "Start practice");
    }
  };

  const loadHome = async () => {
    setError("home-chat-error", "");
    let learning = null;
    let recommendation = null;
    try {
      learning = await request("/api/learning");
      state.learning = learning || state.learning;
      if (learning && learning.personality) renderHomePersonality(learning.personality);
      recommendation = learning && learning.recommendation ? learning.recommendation : null;
      renderHomeRecommendation(recommendation);
      renderResumeCard(learning && learning.active_lesson);
      renderHomeSuggestions(learning && learning.plan ? learning.plan : [], recommendation);
    } catch (ignored) {
      renderHomeRecommendation(null);
      renderResumeCard(null);
      renderHomeSuggestions([]);
    }
    await loadChatHistory();
    try {
      const modelData = await request("/api/model");
      state.model = normalizeRuntime(modelData);
      updateModelPill(state.model);
    } catch (ignored) {
      /* Model details can load from System & Model later. */
    }
  };

  const bindHome = () => {
    const threadFilter = byId("chat-thread-filter");
    if (threadFilter) threadFilter.addEventListener("input", () => {
      state.chatThreadFilter = String(threadFilter.value || "");
      renderChatThreads();
    });
    const form = byId("home-chat-form");
    if (form) form.addEventListener("submit", sendHomeChat);
    const clear = byId("home-chat-clear");
    if (clear) clear.addEventListener("click", clearSavedChat);
    const stopChat = byId("home-chat-stop");
    if (stopChat) stopChat.addEventListener("click", stopHomeChat);
    const retryChat = byId("home-chat-retry");
    if (retryChat) retryChat.addEventListener("click", retryLastReply);
    const editChat = byId("home-chat-edit-last");
    if (editChat) editChat.addEventListener("click", editLastMessage);
    const startGame = byId("home-start-game");
    if (startGame) startGame.addEventListener("click", startRecommendedGame);
    const practiceHome = byId("home-practice-weak");
    if (practiceHome) practiceHome.addEventListener("click", practiceWeakGames);
    const openLearn = byId("chat-open-learn");
    if (openLearn) openLearn.addEventListener("click", () => showView("learn"));
    const openGames = byId("chat-open-games");
    if (openGames) openGames.addEventListener("click", () => {
      showView("learn");
      const select = byId("learn-game-template");
      if (select) {
        const holder = select.closest ? select.closest("details") : closestDetails(select);
        if (holder) holder.open = true;
        if (select.focus) select.focus();
      }
    });
    const resumeBtn = byId("home-resume-btn");
    if (resumeBtn) resumeBtn.addEventListener("click", () => {
      resumeActiveLesson().catch((error) => setError("lesson-error", friendlyApiError(error, "The lesson could not resume.")));
    });
    const threadNew = byId("chat-thread-new");
    if (threadNew) threadNew.addEventListener("click", newChatThread);
    const threadRename = byId("chat-thread-rename");
    if (threadRename) threadRename.addEventListener("click", renameChatThread);
    const threadDelete = byId("chat-thread-delete");
    if (threadDelete) threadDelete.addEventListener("click", deleteChatThread);
    const threadExport = byId("chat-thread-export");
    if (threadExport) threadExport.addEventListener("click", exportChatMarkdown);
  };
