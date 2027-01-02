/* OffGrid Command Center: global bindings and startup. */
"use strict";

  /* ---------------------------------------------------------------- */
  /* Global bindings                                                 */
  /* ---------------------------------------------------------------- */

  const closeSearchResults = () => {
    if (state.searchTimer) {
      window.clearTimeout(state.searchTimer);
      state.searchTimer = 0;
    }
    const panel = byId("global-search-results");
    if (panel) panel.hidden = true;
    const close = byId("global-search-close");
    if (close) close.hidden = true;
  };

  const openSearchResult = (group, item) => {
    const entry = item && typeof item === "object" ? item : { title: String(item || "") };
    closeSearchResults();
    if (group === "topics" || group === "lessons") {
      const topicId = String(entry.topic_id || entry.id || "");
      setActiveView("learn");
      syncHash("learn", true);
      focusViewTitle();
      Promise.resolve(loadLearning()).catch(() => {}).then(() => {
        if (topicId) startLesson(topicId);
        else {
          const plan = byId("learn-plan-list");
          if (plan && typeof plan.scrollIntoView === "function") {
            try { plan.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (ignored) { /* ignore */ }
          }
        }
      });
      return;
    }
    if (group === "manuals") {
      const title = String(entry.title || state.searchQuery || "");
      setActiveView("library");
      syncHash("library", true);
      focusViewTitle();
      Promise.resolve(loadLibrary()).catch(() => {}).then(() => {
        const input = byId("library-manual-query");
        if (input) input.value = title;
        state.libraryManualQuery = title;
        if (entry.id) openManual(String(entry.id), title);
      });
      return;
    }
    if (group === "notes") {
      const query = String(entry.title || entry.path || state.searchQuery || "");
      setActiveView("library");
      syncHash("library", true);
      focusViewTitle();
      Promise.resolve(loadLibrary()).catch(() => {}).then(() => {
        state.libraryNoteFilter = query;
        const filter = byId("library-note-filter");
        if (filter) filter.value = query;
        renderLibraryNotes(state.library || {});
      });
      return;
    }
    if (group === "field") {
      const id = String(entry.id || entry.card_id || "");
      setActiveView("field");
      syncHash("field", true);
      focusViewTitle();
      Promise.resolve(loadFieldMode()).catch(() => {}).then(() => {
        if (!id) return;
        const info = state.fieldMode || {};
        const cards = Array.isArray(info.cards) ? info.cards : [];
        const checklists = Array.isArray(info.checklists) ? info.checklists : [];
        if (cards.some((card) => String(card.id) === id)) openFieldCard(id, false);
        else if (checklists.some((item) => String(item.id) === id)) openFieldChecklist(id, false);
      });
      return;
    }
    showView(entry.view || "library");
  };

  const renderSearchResults = (data, query) => {
    const panel = byId("global-search-results");
    if (!panel) return;
    clearNode(panel);
    panel.hidden = false;
    const close = byId("global-search-close");
    if (close) close.hidden = false;
    const groups = data && data.groups && typeof data.groups === "object" ? data.groups : {};
    const labels = [
      ["topics", "Topics"],
      ["lessons", "Lessons"],
      ["manuals", "Manuals"],
      ["notes", "Notes"],
      ["field", "Field cards and checklists"]
    ];
    let total = 0;
    panel.appendChild(make("div", { className: "search-head" }, [
      make("strong", { text: query ? "Local search: " + query : "Local search" }),
      make("span", { className: "muted small", text: "Searching only this computer" })
    ]));
    if (data && data.public_only) {
      panel.appendChild(make("p", { className: "muted small search-locked-note", text: String(data.notice || "Private notes and manuals are hidden while locked.") }));
    }
    labels.forEach(([key, label]) => {
      const items = Array.isArray(groups[key]) ? groups[key] : [];
      if (!items.length) return;
      total += items.length;
      const section = make("section", { className: "search-group" }, [
        make("h3", { text: label })
      ]);
      items.slice(0, 5).forEach((item) => {
        const value = item && typeof item === "object" ? item : { title: String(item || "") };
        const title = String(value.title || value.name || value.label || value.topic_id || value.id || "Result");
        const detail = String(value.subtitle || value.detail || value.snippet || value.reason || value.preview || value.path || "");
        section.appendChild(make("button", {
          type: "button",
          className: "search-result-button",
          on: { click: () => openSearchResult(key, value) }
        }, [
          make("strong", { text: title }),
          detail ? make("span", { className: "item-detail", text: shortText(detail, 160) }) : null
        ]));
      });
      panel.appendChild(section);
    });
    if (!total) {
      panel.appendChild(make("p", { className: "empty-note", text: "No local matches. Try other words or add manuals and notes." }));
    }
  };

  const runGlobalSearch = async (query) => {
    const text = String(query || "").trim();
    const panel = byId("global-search-results");
    if (!text) {
      closeSearchResults();
      return;
    }
    state.searchQuery = text;
    if (panel) {
      clearNode(panel);
      panel.hidden = false;
      panel.appendChild(make("p", { className: "empty-note", text: "Searching local topics, manuals, notes and field cards…" }));
    }
    const close = byId("global-search-close");
    if (close) close.hidden = false;
    try {
      const data = await request("/api/search" + "?q=" + encodeURIComponent(text) + "&limit=5", { timeout: 30000 });
      renderSearchResults(data, text);
    } catch (error) {
      if (panel) {
        clearNode(panel);
        panel.hidden = false;
        panel.appendChild(make("p", { className: "empty-note", text: "Local search failed: " + friendlyApiError(error, "try again") }));
      }
    }
  };

  const bindGlobalSearch = () => {
    const form = byId("global-search-form");
    const input = byId("global-search-input");
    const close = byId("global-search-close");
    if (close) close.addEventListener("click", closeSearchResults);
    if (form) form.addEventListener("submit", (event) => {
      if (event && event.preventDefault) event.preventDefault();
      if (state.searchTimer) {
        window.clearTimeout(state.searchTimer);
        state.searchTimer = 0;
      }
      const query = input ? String(input.value || "").trim() : "";
      if (!query) {
        closeSearchResults();
        return;
      }
      runGlobalSearch(query);
    });
    if (input) {
      input.addEventListener("input", () => {
        const query = String(input.value || "").trim();
        if (!query) {
          closeSearchResults();
          return;
        }
        if (state.searchTimer) window.clearTimeout(state.searchTimer);
        state.searchTimer = window.setTimeout(() => {
          runGlobalSearch(query);
        }, 220);
      });
    }
  };

  const bindGlobal = () => {
    bindGlobalSearch();
    document.querySelectorAll(".nav-button").forEach((button) => {
      button.addEventListener("click", () => showView(button.dataset.view));
    });
    document.querySelectorAll("[data-goto]").forEach((button) => {
      button.addEventListener("click", () => showView(button.dataset.goto));
    });
    const overviewBackup = byId("overview-backup-open");
    if (overviewBackup) overviewBackup.addEventListener("click", () => {
      const panel = byId("backup-schedule-panel");
      if (!panel) return;
      panel.open = true;
      let node = panel.parentElement;
      while (node) {
        if (String(node.tagName || "").toUpperCase() === "DETAILS") node.open = true;
        node = node.parentElement;
      }
      if (typeof panel.scrollIntoView === "function") panel.scrollIntoView({ block: "start" });
    });
    const menu = byId("menu-toggle");
    if (menu) menu.addEventListener("click", () => {
      const open = document.body.classList.toggle("nav-open");
      menu.setAttribute("aria-expanded", open ? "true" : "false");
    });
    const heroLearn = byId("hero-continue-learning");
    if (heroLearn) heroLearn.addEventListener("click", () => showView("learn"));
    const heroModel = byId("hero-open-model");
    if (heroModel) heroModel.addEventListener("click", () => showView("system"));
    const refresh = byId("refresh-view");
    if (refresh) refresh.addEventListener("click", async () => {
      try {
        const [overview, onboarding] = await Promise.all([
          request("/api/overview"),
          state.firstRun ? Promise.resolve(state.onboarding) : request("/api/onboarding")
        ]);
        state.overview = overview;
        if (state.firstRun) state.onboarding = onboarding;
        if (overview.profile) state.profile = overview.profile;
        renderOverview(overview);
        loadHouseState();
        await loadView(state.activeView);
        if (state.activeView !== "control") await refreshPeerSettings();
      } catch (error) {
        showBanner(friendlyApiError(error, "Refresh failed."), true);
      }
    });
    bindLock();
    bindHome();
    bindOnboarding();
    bindSystem();
    bindGuidedSetup();
    bindLearn();
    bindField();
    bindLanguage();
    bindHub();
    bindCompanion();
    bindSecurity();
    bindLibrary();
    bindCoding();
    if (typeof bindSystemWeb === "function") bindSystemWeb();
    else if (window.OffGridScoutGuide) window.OffGridScoutGuide.setup();
    document.querySelectorAll("[data-house-armed]").forEach((button) => {
      button.addEventListener("click", () => setHouseArmed(button.dataset.houseArmed === "true"));
    });
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) loadHouseState();
    });
    if (typeof window.addEventListener === "function") {
      window.addEventListener("focus", () => loadHouseState());
    }
    startHouseStatePolling();
    setActiveView(state.activeView);
    syncHash(state.activeView, false);
    const handleLocationChange = () => {
      const next = viewFromHash();
      if (!next || next === state.activeView) return;
      setActiveView(next);
      loadView(next);
      focusViewTitle();
    };
    if (window.addEventListener) {
      window.addEventListener("popstate", handleLocationChange);
      window.addEventListener("hashchange", handleLocationChange);
    }
    document.addEventListener("keydown", (event) => {
      const key = String((event && event.key) || "").toLowerCase();
      const target = (event && event.target) || document.activeElement;
      const tag = target && target.tagName ? String(target.tagName).toUpperCase() : "";
      const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || Boolean(target && target.isContentEditable);
      if ((event && (event.ctrlKey || event.metaKey)) && key === "k") {
        if (event.preventDefault) event.preventDefault();
        const input = byId("global-search-input");
        if (input && typeof input.focus === "function") input.focus();
        return;
      }
      if (key === "/" && !typing) {
        if (event.preventDefault) event.preventDefault();
        const input = byId("global-search-input");
        if (input && typeof input.focus === "function") input.focus();
        return;
      }
      if (key === "escape") {
        closeSearchResults();
        if (document.body && document.body.classList && document.body.classList.contains("nav-open")) {
          document.body.classList.remove("nav-open");
          const menu = byId("menu-toggle");
          if (menu) menu.setAttribute("aria-expanded", "false");
        }
      }
    });
  };

  const followSetupLanguage = () => new Promise((resolve) => {
    try {
      const explicit = new URLSearchParams(window.location.search || "").get("lang") || "";
      const i18n = window.OffGridI18n || {};
      const supported = Array.isArray(i18n.supported) ? i18n.supported : [];
      if (explicit || typeof i18n.lang !== "function" || typeof i18n.setLang !== "function" || typeof request !== "function") {
        resolve(false);
        return;
      }
      const current = String(i18n.lang() || "").toLowerCase();
      request("/api/language-choice", { timeout: 3000 })
        .then((data) => {
          const chosen = String((data && data.language) || "").trim().toLowerCase();
          if (chosen && chosen !== current && supported.indexOf(chosen) >= 0) {
            resolve(true);
            i18n.setLang(chosen);
            return;
          }
          resolve(false);
        })
        .catch(() => resolve(false));
    } catch (error) {
      resolve(false);
    }
  });

  const start = () => {
    const initial = viewFromHash();
    if (initial) state.activeView = initial;
    bindGlobal();
    followSetupLanguage().then((reloading) => {
      if (reloading) return;
      refreshLockStatus().catch(() => {}).finally(() => loadInitial());
    });
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
