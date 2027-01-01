/* OffGrid Command Center: learning game. */
"use strict";

  /* ---------------------------------------------------------------- */
  /* Learn game                                                      */
  /* ---------------------------------------------------------------- */

  const progressFrom = (data) => {
    if (!data) return {};
    if (data.progress && typeof data.progress === "object") return data.progress;
    return data;
  };

  const updateLearnStats = (progress) => {
    const p = progress || {};
    setText("learn-xp", p.xp !== undefined ? p.xp : 0);
    setText(
      "learn-level",
      (p.level || 1) + (p.level_title ? " · " + p.level_title : "")
    );
    setText("learn-streak", (p.streak_days || 0) + (Number(p.streak_days || 0) === 1 ? " day" : " days"));
    const streakNode = byId("learn-streak");
    if (streakNode && Number(p.streak_grace_remaining || 0) > 0) {
      streakNode.title = "One missed day can be bridged without losing your streak.";
    }
    if (p.due_reviews !== undefined) {
      const due = Array.isArray(p.due_reviews) ? p.due_reviews.length : Number(p.due_reviews || 0);
      setText("learn-due", Number.isFinite(due) ? due : 0);
    }
  };

  const learnScoutArt = {
    idle: "./assets/characters/scout/scout-master-fixed-eyes.webp",
    greet: "./assets/characters/scout/scout-waving.webp",
    teaching: "./assets/characters/scout/scout-teacher.webp",
    correct: "./assets/characters/scout/scout-thumbs-up.webp",
    wrong: "./assets/characters/scout/scout-expr-confused.webp",
    complete: "./assets/characters/scout/scout-expr-celebrating.webp",
    proud: "./assets/characters/scout/scout-expr-proud.webp",
    curious: "./assets/characters/scout/scout-expr-surprised.webp",
    sleepy: "./assets/characters/scout/scout-expr-sleepy.webp"
  };

  const learnScoutSay = (value) =>
    typeof offgridTr === "function" ? offgridTr(String(value || "")) : String(value || "");

  const setLearnScout = (mood, message) => {
    const key = learnScoutArt[mood] ? mood : "idle";
    const image = byId("learn-scout");
    const card = byId("learn-scout-card");
    if (image) {
      const src = learnScoutArt[key];
      if (image.getAttribute("src") !== src) image.setAttribute("src", src);
      image.dataset.mood = key;
    }
    if (card) card.dataset.mood = key;
    const bubble = byId("learn-scout-bubble-text");
    if (bubble && message) bubble.textContent = learnScoutSay(message);
  };

  const masteryStateLabel = (row) => {
    if (row && row.mastery_label) return String(row.mastery_label);
    const raw = String((row && row.mastery_state) || "").toLowerCase();
    const labels = { new: "New", practiced: "Practiced", mastered: "Mastered", due: "Due for review" };
    if (labels[raw]) return labels[raw];
    return Number(row && row.mastery) > 0 ? "Practiced" : "New";
  };

  const populateDomainSelect = (domains) => {
    const select = byId("learn-topic-domain");
    if (!select) return;
    const current = select.value;
    clearNode(select);
    domainsFrom({ domains }).forEach((domain) => {
      const id = String(domain.id || domain);
      const name = String(domain.name || id);
      select.appendChild(make("option", { value: id, text: name.endsWith("Custom") ? name : name + (id === "custom" ? "" : " · " + id) }));
    });
    if (!domainsFrom({ domains }).some((domain) => String(domain.id || domain) === "custom")) {
      select.appendChild(make("option", { value: "custom", text: "Custom topic" }));
    }
    if (current) select.value = current;
  };

  const renderPlan = (plan) => {
    const container = byId("learn-plan-list");
    if (!container) return;
    clearNode(container);
    if (!Array.isArray(plan) || !plan.length) {
      container.appendChild(make("p", { className: "empty-note", text: "No topics yet. Add any topic below to build your path." }));
      return;
    }
    plan.forEach((item, index) => {
      const mastery = Math.max(0, Math.min(100, masteryInPercent(item.mastery))) / 100;
      const reasons = Array.isArray(item.reasons) ? item.reasons : [];
      const stateLabel = masteryStateLabel(item);
      const opportunities = Number(item.opportunities || 0);
      const target = Number(item.opportunities_target || 7);
      const itemNode = make("article", { className: "plan-item", dataset: { topicId: String(item.topic_id || "") } });
      itemNode.appendChild(
        make("div", { className: "plan-top" }, [
          make("div", {}, [
            make("strong", { text: item.title || item.topic_id || "Topic" }),
            make("div", { className: "plan-meta", text: [item.domain || "topic", stateLabel, "mastery " + Math.round(mastery * 100) + "%", opportunities + " of " + target + " practice chances"].join(" · ") })
          ]),
          make("span", { className: "badge " + (item.due || item.mastery_state === "due" || item.status === "review" ? "warn" : "info"), text: item.due || item.mastery_state === "due" ? "Due for review" : stateLabel })
        ])
      );
      if (reasons.length) {
        const list = make("ul", { className: "reason-list" });
        reasons.slice(0, 1).forEach((reason) => list.appendChild(make("li", { text: String(reason) })));
        itemNode.appendChild(list);
      }
      const track = make("div", { className: "mastery-track", "aria-hidden": "true" }, [
        make("div", { className: "mastery-fill", style: "width: " + Math.round(mastery * 100) + "%" })
      ]);
      itemNode.appendChild(track);
      itemNode.appendChild(
        make("div", { className: "plan-actions" }, [
          make("button", {
            type: "button",
            className: "button small primary",
            text: index === 0 ? "Start next mission" : "Start mission",
            on: { click: () => startLesson(item.topic_id) }
          }),
          make("button", {
            type: "button",
            className: "button small secondary",
            text: "↑",
            "aria-label": "Move topic up",
            disabled: index === 0,
            on: { click: () => movePlanTopic(index, -1, plan) }
          }),
          make("button", {
            type: "button",
            className: "button small secondary",
            text: "↓",
            "aria-label": "Move topic down",
            disabled: index === plan.length - 1,
            on: { click: () => movePlanTopic(index, 1, plan) }
          })
        ])
      );
      container.appendChild(itemNode);
    });
  };

  const movePlanTopic = async (index, delta, plan) => {
    const target = index + delta;
    if (target < 0 || target >= plan.length) return;
    const ids = plan.map((item) => item.topic_id);
    const temp = ids[index];
    ids[index] = ids[target];
    ids[target] = temp;
    try {
      await request("/api/learning/order", { method: "POST", body: { order: ids } });
      await loadLearning();
    } catch (error) {
      toast(friendlyApiError(error, "The order could not be saved."), true);
    }
  };

  const renderProjectBlock = (info) => {
    const project = (info && info.project) || {};
    const templates = Array.isArray(info && info.project_templates) ? info.project_templates : [];
    const select = byId("learn-project-template");
    if (select) {
      const current = select.value;
      clearNode(select);
      select.appendChild(make("option", { value: "", text: "Choose a template (optional)" }));
      templates.forEach((tpl) => {
        const id = String(tpl.id || "");
        if (!id) return;
        select.appendChild(make("option", { value: id, text: String(tpl.title || id), title: String(tpl.summary || "") }));
      });
      if (current && templates.some((tpl) => String(tpl.id) === current)) select.value = current;
      if (project.stored_template && templates.some((tpl) => String(tpl.id) === project.stored_template)) {
        select.value = String(project.stored_template);
      }
    }
    const nameInput = byId("learn-project-name");
    if (nameInput && document.activeElement !== nameInput) {
      nameInput.value = String(project.stored_project || "");
    }
    const stored = String(project.stored_project || "");
    if (stored) {
      const parts = ["Project: " + stored];
      if (project.title && project.title !== stored) parts.push(String(project.title));
      if (Number(project.total)) parts.push(Number(project.completed || 0) + " of " + Number(project.total) + " topics mastered");
      if (project.next_topic && project.next_topic.title) parts.push("Next: " + String(project.next_topic.title));
      setText("learn-project-summary", parts.join(" · "));
    } else {
      setText("learn-project-summary", "No real project set yet. Pick a template or type a task you want to finish.");
    }
    const rowsBox = byId("learn-project-rows");
    if (rowsBox) {
      clearNode(rowsBox);
      const rows = Array.isArray(project.topic_rows) ? project.topic_rows : [];
      if (!rows.length) {
        rowsBox.appendChild(make("p", { className: "empty-note", text: "Set a project to see its topics and progress here." }));
      }
      rows.slice(0, 6).forEach((row) => {
        const mastery = Math.round((Number(row.mastery) || 0) * 100);
        rowsBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(row.title || row.topic_id || "Topic") }),
              make("span", { className: "item-detail", text: String(row.status || "new") + " · mastery " + mastery + "%" })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", {
                type: "button",
                className: "button small secondary",
                text: "Start",
                on: { click: () => startLesson(row.topic_id) }
              })
            ])
          ])
        );
      });
    }
    const reviewBox = byId("learn-review-list");
    if (reviewBox) {
      clearNode(reviewBox);
      const planner = info && info.review_planner && typeof info.review_planner === "object" ? info.review_planner : null;
      let schedule = [];
      if (planner) {
        const due = Array.isArray(planner.due) ? planner.due.map((row) => ({ ...(row || {}), due: true })) : [];
        const upcoming = Array.isArray(planner.upcoming) ? planner.upcoming : [];
        schedule = due.concat(upcoming);
      } else if (Array.isArray(info && info.review_schedule)) {
        schedule = info.review_schedule;
      }
      if (!schedule.length) {
        reviewBox.appendChild(make("p", { className: "empty-note", text: "No reviews scheduled yet. Finish a mission to start the review queue." }));
      }
      schedule.slice(0, 8).forEach((row) => {
        const weak = Array.isArray(row.weak_points) && row.weak_points.length ? " · weak: " + row.weak_points.slice(0, 2).map((item) => String(item && item.label ? item.label : item)).join(", ") : "";
        let when = "";
        if (row.due) when = row.days_overdue ? "overdue " + Number(row.days_overdue) + " day(s)" : "due now";
        else if (row.days_until !== undefined) when = "in " + Number(row.days_until) + " day(s)";
        else if (row.next_review || row.due_at) when = "next " + formatTime(row.next_review || row.due_at);
        const topicId = String(row.topic_id || row.id || "");
        reviewBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(row.title || row.topic_title || row.topic_id || "Review") }),
              make("span", { className: "item-detail", text: [when, row.reason || "", weak].filter(Boolean).join(" · ") || (row.due ? "due now" : "upcoming") })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", {
                type: "button",
                className: "button small primary",
                text: "Start review",
                disabled: !topicId,
                on: { click: () => startLesson(topicId) }
              }),
              topicId ? make("button", {
                type: "button",
                className: "button small secondary",
                text: "Postpone",
                on: { click: () => postponeReview(topicId) }
              }) : null
            ])
          ])
        );
      });
    }
  };

  const renderTopicProgress = (info) => {
    const box = byId("learn-progress-list");
    if (!box) return;
    clearNode(box);
    const data = info || {};
    let rows = Array.isArray(data.topic_progress) ? data.topic_progress.slice() : [];
    if (!rows.length && data.progress && data.progress.topics && typeof data.progress.topics === "object") {
      rows = Object.entries(data.progress.topics).map(([topicId, record]) => ({
        ...(record && typeof record === "object" ? record : {}),
        topic_id: topicId
      }));
    }
    const known = [];
    (Array.isArray(data.topics) ? data.topics : []).forEach((item) => known.push(item));
    (Array.isArray(data.plan) ? data.plan : []).forEach((item) => known.push(item));
    const titleFor = (row) => {
      if (row.title || row.topic_title) return String(row.title || row.topic_title);
      const found = known.find((item) => String(item.topic_id || item.id || "") === String(row.topic_id || ""));
      return found ? String(found.title || found.topic_id || "Topic") : String(row.topic_id || "Topic").replace(/[-_]+/g, " ");
    };
    if (!rows.length) {
      box.appendChild(make("p", { className: "empty-note", text: "Finish a lesson to see topic progress and weak spots here." }));
      return;
    }
    rows.slice(0, 20).forEach((row) => {
      const topicId = String(row.topic_id || row.id || "");
      const masteryPercent = masteryInPercent(row.mastery);
      const mastery = masteryPercent / 100;
      const weakRaw = row.weak_points || row.weak_spots || [];
      const weakItems = Array.isArray(weakRaw) ? weakRaw.map((item) => {
        if (item && typeof item === "object") {
          const key = String(item.key || item.id || item.label || "");
          return { key: key || String(item.label || ""), label: String(item.label || item.title || key) };
        }
        const key = String(item || "");
        return { key, label: key.replace(/_/g, " ") };
      }).filter((item) => item.key) : [];
      const next = row.next_review || row.due_at || row.next_review_at || "";
      const attempts = row.attempts !== undefined ? row.attempts : row.games_played !== undefined ? row.games_played : row.sessions;
      const stateLabel = masteryStateLabel(row);
      const opportunities = Number(row.opportunities || 0);
      const target = Number(row.opportunities_target || 7);
      const detail = [
        stateLabel,
        "mastery " + masteryPercent + "%",
        target ? opportunities + " of " + target + " practice chances" : "",
        row.xp !== undefined ? Number(row.xp) + " XP" : "",
        attempts !== undefined ? Number(attempts) + " attempt" + (Number(attempts) === 1 ? "" : "s") : "",
        next ? "next review " + formatTime(next) : ""
      ].filter(Boolean).join(" · ");
      const item = make("div", { className: "list-item progress-item" }, [
        make("div", { className: "item-main" }, [
          make("strong", { text: titleFor(row) }),
          make("span", { className: "item-detail", text: detail }),
          make("div", { className: "mastery-track", "aria-hidden": "true" }, [
            make("div", { className: "mastery-fill", style: "width: " + masteryPercent + "%" })
          ])
        ])
      ]);
      if (weakItems.length) {
        const weakRow = make("div", { className: "weak-row" });
        weakItems.slice(0, 4).forEach((weak) => {
          weakRow.appendChild(make("span", { className: "weak-chip" }, [
            make("span", { text: weak.label }),
            make("button", {
              type: "button",
              className: "button small secondary",
              text: "Mark fixed",
              "aria-label": "Mark weak spot fixed: " + weak.label,
              on: { click: () => clearWeakSpot(topicId, weak.key) }
            })
          ]));
        });
        item.appendChild(weakRow);
      }
      box.appendChild(item);
    });
  };

  const clearWeakSpot = async (topicId, weakKey) => {
    if (!topicId || !weakKey) return;
    setError("lesson-error", "");
    try {
      await request("/api/learning/weak-spot/clear", {
        method: "POST",
        body: { topic_id: topicId, weak_key: weakKey },
        timeout: 30000
      });
      toast("Weak spot marked fixed.");
      await loadLearning();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "That weak spot could not be updated."));
    }
  };

  const postponeReview = async (topicId) => {
    if (!topicId) return;
    setError("lesson-error", "");
    try {
      await request("/api/learning/review/postpone", {
        method: "POST",
        body: { topic_id: topicId, days: 1 },
        timeout: 30000
      });
      toast("Review postponed by one day.");
      await loadLearning();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "That review could not be postponed."));
    }
  };

  const renderCustomTopics = (info) => {
    const box = byId("learn-custom-topics");
    if (!box) return;
    clearNode(box);
    const data = info || {};
    const profile = data.profile || {};
    const prefs = profile.preferences || profile;
    let custom = Array.isArray(profile.custom_topics) ? profile.custom_topics.slice() : [];
    if (!custom.length && Array.isArray(prefs.custom_topics)) custom = prefs.custom_topics.slice();
    custom = custom.map((item) => typeof item === "object" && item ? item : { title: String(item || "") }).filter((item) => item.title || item.id || item.topic_id);
    if (!custom.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No custom topics yet. Add one in “Add any topic” above." }));
      return;
    }
    custom.forEach((topic) => {
      const id = String(topic.id || topic.topic_id || "");
      const title = String(topic.title || id || "Custom topic");
      const archived = Boolean(topic.archived);
      box.appendChild(
        make("div", { className: "list-item", dataset: { topicId: id } }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: title + (archived ? " · Archived" : "") }),
            make("span", { className: "item-detail", text: [topic.domain || "", topic.description || topic.summary || ""].filter(Boolean).join(" · ") })
          ]),
          make("div", { className: "item-actions" }, [
            make("button", { type: "button", className: "button small secondary", text: "Edit", disabled: !id, on: { click: () => editCustomTopic(topic) } }),
            make("button", { type: "button", className: "button small secondary", text: archived ? "Restore" : "Archive", disabled: !id, on: { click: () => toggleCustomTopic(topic) } }),
            make("button", { type: "button", className: "button small danger", text: "Delete", disabled: !id, on: { click: () => deleteCustomTopic(topic) } })
          ])
        ])
      );
    });
  };

  const editCustomTopic = async (topic) => {
    const id = String((topic && (topic.id || topic.topic_id)) || "");
    if (!id) return;
    const title = askPrompt("Topic title", String(topic.title || ""));
    if (title === null) return;
    const cleanTitle = title.trim().slice(0, 100);
    if (!cleanTitle) {
      setError("lesson-error", "Enter a topic title first.");
      return;
    }
    const description = askPrompt("Topic description (optional)", String(topic.description || topic.summary || ""));
    const body = { topic_id: id, title: cleanTitle };
    if (description !== null) body.description = description.trim().slice(0, 1000);
    if (topic.domain) body.domain = String(topic.domain);
    setError("lesson-error", "");
    try {
      await request("/api/learning/topic/update", { method: "POST", body, timeout: 30000 });
      toast("Custom topic updated.");
      await loadLearning();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "That custom topic could not be updated."));
    }
  };

  const toggleCustomTopic = async (topic) => {
    const id = String((topic && (topic.id || topic.topic_id)) || "");
    if (!id) return;
    const archived = !Boolean(topic.archived);
    setError("lesson-error", "");
    try {
      await request("/api/learning/topic/archive", {
        method: "POST",
        body: { topic_id: id, archived },
        timeout: 30000
      });
      toast(archived ? "Custom topic archived." : "Custom topic restored.");
      await loadLearning();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "That custom topic could not be changed."));
    }
  };

  const deleteCustomTopic = async (topic) => {
    const id = String((topic && (topic.id || topic.topic_id)) || "");
    if (!id) return;
    if (!window.confirm("Delete custom topic “" + String(topic.title || id) + "”? Its saved progress will also be removed.")) return;
    setError("lesson-error", "");
    try {
      await request("/api/learning/topic/delete", { method: "POST", body: { topic_id: id }, timeout: 30000 });
      toast("Custom topic deleted.");
      await loadLearning();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "That custom topic could not be deleted."));
    }
  };

  const populatePracticeControls = (info) => {
    const topicSelect = byId("learn-practice-topic");
    if (topicSelect) {
      const current = String(topicSelect.value || "");
      clearNode(topicSelect);
      topicSelect.appendChild(make("option", { value: "", text: "Weak spots from all topics" }));
      const rows = Array.isArray(info && info.topics) && info.topics.length ? info.topics : (Array.isArray(info && info.plan) ? info.plan : []);
      const seen = new Set();
      rows.forEach((row) => {
        const id = String((row && (row.topic_id || row.id)) || "");
        if (!id || seen.has(id) || row.archived) return;
        seen.add(id);
        topicSelect.appendChild(make("option", { value: id, text: String(row.title || row.topic_title || id) }));
      });
      if (current && seen.has(current)) topicSelect.value = current;
    }
    const gameSelect = byId("learn-practice-game");
    if (gameSelect) {
      const current = String(gameSelect.value || "");
      clearNode(gameSelect);
      gameSelect.appendChild(make("option", { value: "", text: "Mixed games" }));
      const templates = Array.isArray(info && info.game_templates) ? info.game_templates : [];
      const seen = new Set();
      templates.forEach((tpl) => {
        const id = String((tpl && (tpl.id || tpl.template_id)) || "");
        if (!id || seen.has(id)) return;
        seen.add(id);
        gameSelect.appendChild(make("option", { value: id, text: String(tpl.title || id) }));
      });
      if (current && seen.has(current)) gameSelect.value = current;
    }
  };

  const practiceFocusText = (data, session) => {
    const raw = data && (data.focus_label || data.focus || data.practice_focus) || (session && session.lesson && (session.lesson.focus_label || session.lesson.practice_focus));
    if (!raw) return "";
    if (typeof raw === "string") return "Focus: " + raw;
    if (typeof raw === "object") {
      const parts = [];
      if (raw.topic_title || raw.title || raw.topic_id) parts.push(String(raw.topic_title || raw.title || raw.topic_id));
      if (raw.game_type || raw.game || raw.template_title) parts.push(String(raw.template_title || raw.game_type || raw.game));
      if (raw.label) parts.unshift(String(raw.label));
      if (parts.length) return "Focus: " + parts.join(" · ");
    }
    return "";
  };

  const renderQuickStart = (info) => {
    const box = byId("learn-quick-start-options");
    const section = byId("learn-quick-start");
    if (!box) {
      if (section) section.hidden = true;
      return;
    }
    clearNode(box);
    const options = Array.isArray(info && info.quick_start_options) ? info.quick_start_options : [];
    if (!options.length) {
      if (section) section.hidden = true;
      return;
    }
    if (section) section.hidden = false;
    options.forEach((option) => {
      if (!option || typeof option !== "object" || !option.id) return;
      box.appendChild(
        make("button", {
          type: "button",
          className: "button small secondary quick-start-button",
          text: String(option.label || option.id),
          title: String(option.summary || ""),
          on: { click: () => startQuickStart(String(option.id)) }
        })
      );
    });
  };

  const startQuickStart = async (goal) => {
    setError("lesson-error", "");
    const note = byId("learn-quick-start-note");
    if (note) note.textContent = "Starting your 5-minute mission…";
    const buttons = document.querySelectorAll("#learn-quick-start-options button");
    buttons.forEach((button) => { button.disabled = true; });
    try {
      const data = await request("/api/learning/quick-start", {
        method: "POST",
        body: { goal: goal || "not_sure" },
        timeout: 120000
      });
      const session = extractSession(data);
      if (!session) throw new Error("The learning service returned no lesson.");
      state.lesson = session.lesson;
      state.stepIndex = 0;
      state.advanceReady = null;
      state.lessonComplete = false;
      state.lastAnswer = null;
      if (session.progress) updateLearnStats(progressFrom(session.progress));
      if (note) note.textContent = "Short mission ready. Take it one step at a time.";
      renderLesson();
      const card = document.querySelector(".lesson-card");
      if (card && card.scrollIntoView) card.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      const message = friendlyApiError(error, "The short mission could not start.");
      if (note) note.textContent = "";
      setError("lesson-error", message);
      toast(message, true);
    } finally {
      buttons.forEach((button) => { button.disabled = false; });
    }
  };

  const renderLearning = (data) => {
    const info = data || {};
    state.learning = info;
    if (info.profile) state.profile = { ...(state.profile || {}), preferences: { ...((state.profile && state.profile.preferences) || {}), ...(info.profile.preferences || {}), ...(info.profile || {}) } };
    const profile = info.profile || {};
    const prefs = profile.preferences || profile || {};
    const progress = progressFrom(info);
    updateLearnStats(progress);
    if (state.lesson) {
      setLearnScout("teaching", "I'll show one phrase at a time. No rush.");
    } else if (Number(progress.completed_lessons || 0) > 0) {
      setLearnScout("proud", "Proud of you. Pick the next mission when you are ready.");
    } else {
      setLearnScout("greet", "Hi, I'm Scout. Pick a mission and we'll learn together. No streaks, no pressure.");
    }
    populateDomainSelect(info.domains || domainsFrom(state.onboarding));
    const goals = Array.isArray(prefs.goals) ? prefs.goals : [];
    const selectedTopics = Array.isArray(prefs.topics) ? prefs.topics : [];
    const custom = Array.isArray(profile.custom_topics)
      ? profile.custom_topics.map((item) => item.title || item).join(", ")
      : Array.isArray(prefs.custom_topics)
        ? prefs.custom_topics.map((item) => item.title || item).join(", ")
        : "";
    const summaryParts = [];
    if (goals.length) summaryParts.push("Goals: " + goals.map(goalLabel).join(", "));
    if (selectedTopics.length) summaryParts.push("Starter topics: " + selectedTopics.length);
    if (custom) summaryParts.push("Your topics: " + custom);
    if (prefs.region) summaryParts.push("Region: " + String(prefs.region));
    if (prefs.units) summaryParts.push("Units: " + String(prefs.units));
    if (prefs.emergency_number) summaryParts.push("Emergency number: " + String(prefs.emergency_number));
    if (!summaryParts.length) summaryParts.push("Your path starts with safety and practical basics. Add topics any time.");
    setText("learn-profile-summary", summaryParts.join(" · "));
    if (info.personality) {
      renderHomePersonality(info.personality);
      const traits = Array.isArray(info.personality.traits) ? info.personality.traits : [];
      const games = Array.isArray(info.personality.preferred_games) ? info.personality.preferred_games : [];
      setText(
        "learn-personality",
        personalityStyleLabel(info.personality.style) +
          (games.length ? " · favorite: " + games.slice(0, 2).join(", ") : "") +
          (traits.length ? " · " + traits[0] : "")
      );
    }
    const templateSelect = byId("learn-game-template");
    if (templateSelect) {
      const currentTemplate = templateSelect.value;
      const templates = Array.isArray(info.game_templates) ? info.game_templates : [];
      clearNode(templateSelect);
      templateSelect.appendChild(make("option", { value: "", text: "Auto (tailored to me)" }));
      templates.forEach((tpl) => {
        const id = String(tpl.id || "");
        if (!id) return;
        templateSelect.appendChild(make("option", { value: id, text: String(tpl.title || id), title: String(tpl.summary || "") }));
      });
      if (currentTemplate && templates.some((tpl) => String(tpl.id) === currentTemplate)) templateSelect.value = currentTemplate;
    }
    renderProjectBlock(info);
    renderTopicProgress(info);
    populatePracticeControls(info);
    renderCustomTopics(info);
    renderResumeCard(info.active_lesson);
    renderQuickStart(info);
    const plan = info.plan || [];
    renderPlan(plan);
    setText("overview-plan-count", plan.length ? plan.length + " topics ready" : "");
    const active = info.active_lesson;
    if (active && typeof active === "object" && active.lesson && active.completed !== true && !state.lesson) {
      const lesson = { ...active.lesson };
      lesson.lesson_id = active.lesson_id || lesson.lesson_id || "@active";
      state.lesson = lesson;
      state.lessonComplete = false;
      state.advanceReady = null;
      const answers = active.answers && typeof active.answers === "object" ? active.answers : {};
      const checkpoints = Array.isArray(lesson.steps) ? lesson.steps.length + (lesson.final_challenge ? 1 : 0) : 0;
      let next = 0;
      while (next < checkpoints && answers[String(next)] && answers[String(next)].correct) next += 1;
      state.stepIndex = Math.min(next, Math.max(0, checkpoints - 1));
      renderLesson();
    } else if (!state.lesson) {
      showLessonEmpty();
    }
  };

  const loadLearning = async () => {
    setError("lesson-error", "");
    const data = await request("/api/learning");
    if (!state.profile && data.profile) state.profile = data.profile;
    renderLearning(data);
    const aiNote = byId("learn-ai-note");
    if (aiNote) {
      let modelReady = state.model && state.model.model_found && state.model.runtime_found;
      if (!modelReady) {
        try {
          const modelData = await request("/api/model");
          state.model = normalizeRuntime(modelData);
          modelReady = state.model.model_found && state.model.runtime_found;
        } catch (ignored) {
          modelReady = false;
        }
      }
      aiNote.textContent = modelReady
        ? "Embedded model ready: AI lessons start it only when you press Start."
        : "No embedded model yet: offline lessons still work. Provision one in System & Model.";
      const startStatus = byId("learn-start-status");
      const useAiBox = byId("learn-use-ai");
      if (startStatus && !state.lessonStartController) {
        if (useAiBox && useAiBox.checked && !modelReady) {
          startStatus.textContent = "Embedded model is not ready, so the offline lesson bank will be used.";
        } else if (!useAiBox || !useAiBox.checked) {
          startStatus.textContent = "";
        }
      }
    }
  };

  const stopLessonReadAloud = (status) => {
    state.lessonReadToken = Number(state.lessonReadToken || 0) + 1;
    if (typeof fieldStopAudio === "function") fieldStopAudio();
    state.lessonReading = false;
    state.lessonReadBusy = false;
    const btn = byId("lesson-read-btn");
    if (btn) {
      btn.textContent = "Read aloud";
      btn.setAttribute("aria-pressed", "false");
    }
    setText("lesson-read-status", status || "");
  };

  const showLessonEmpty = () => {
    stopLessonReadAloud("");
    const empty = byId("lesson-empty");
    const view = byId("lesson-view");
    if (empty) empty.hidden = false;
    if (view) view.hidden = true;
  };

  const extractSession = (data) => {
    const container = data && typeof data === "object" ? data : {};
    const session = container.session && typeof container.session === "object" ? container.session : container;
    let lesson = session.lesson && typeof session.lesson === "object" ? session.lesson : container.lesson;
    if (!lesson && Array.isArray(session.steps)) lesson = session;
    if (!lesson && Array.isArray(container.steps)) lesson = container;
    if (!lesson) return null;
    if (container.active_lesson && container.active_lesson.lesson && !lesson.steps) {
      lesson = container.active_lesson.lesson;
    }
    lesson = { ...lesson };
    lesson.lesson_id = String(
      session.lesson_id || lesson.lesson_id || container.lesson_id || "@active"
    );
    const progress = container.progress || session.progress || null;
    return { lesson, progress };
  };

  const checkpointsFor = (lesson) => {
    const steps = Array.isArray(lesson && lesson.steps) ? lesson.steps.slice() : [];
    if (lesson && lesson.final_challenge && typeof lesson.final_challenge === "object") steps.push(lesson.final_challenge);
    return steps;
  };

  const startLesson = async (topicId, options) => {
    setError("lesson-error", "");
    const opts = options && typeof options === "object" ? options : {};
    const offline = opts.offline === true || opts.forceOffline === true;
    const useAi = !offline && Boolean(byId("learn-use-ai") && byId("learn-use-ai").checked);
    state.lastLessonRequest = { topicId: topicId || null, gameTemplate: opts.gameTemplate || "" };
    const buttons = document.querySelectorAll("#learn-plan-list button");
    buttons.forEach((button) => { button.disabled = true; });
    const status = byId("learn-start-status");
    const cancelBtn = byId("learn-cancel-start");
    const offlineBtn = byId("learn-offline-start");
    if (status) status.textContent = useAi ? "Contacting embedded model for a richer lesson…" : "Building lesson from the offline bank…";
    if (cancelBtn) {
      cancelBtn.hidden = false;
      cancelBtn.disabled = false;
    }
    if (offlineBtn) offlineBtn.hidden = true;
    const controller = new AbortController();
    state.lessonStartController = controller;
    state.lessonCancelRequested = false;
    try {
      const styleSelect = byId("learn-style");
      const templateSelect = byId("learn-game-template");
      const startBody = { topic_id: topicId || null, use_ai: useAi };
      if (styleSelect && styleSelect.value) startBody.style = styleSelect.value;
      if (opts.gameTemplate) startBody.game_template = String(opts.gameTemplate);
      else if (templateSelect && templateSelect.value) startBody.game_template = templateSelect.value;
      const data = await request("/api/learning/start", {
        method: "POST",
        body: startBody,
        timeout: 300000,
        signal: controller.signal
      });
      const session = extractSession(data);
      if (!session) throw new Error("The learning service returned no lesson.");
      state.lesson = session.lesson;
      state.stepIndex = 0;
      state.advanceReady = null;
      state.lessonComplete = false;
      state.lastAnswer = null;
      if (session.progress) updateLearnStats(progressFrom(session.progress));
      if (status) status.textContent = "Lesson ready.";
      setLearnScout("teaching", "I'll show one phrase at a time. No rush.");
      renderLesson();
      const card = document.querySelector(".lesson-card");
      if (card && card.scrollIntoView) card.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      if (error && error.name === "AbortError" && state.lessonCancelRequested) {
        if (status) status.textContent = "";
        setError("lesson-error", "Lesson start cancelled. You can try the offline lesson instead.");
        if (offlineBtn) offlineBtn.hidden = false;
      } else {
        const message = friendlyApiError(error, "The lesson could not start.");
        if (status) status.textContent = "";
        setError("lesson-error", message);
        showLessonEmpty();
        toast(message, true);
        if (offlineBtn && useAi) offlineBtn.hidden = false;
      }
    } finally {
      if (state.lessonStartController === controller) state.lessonStartController = null;
      if (cancelBtn) {
        cancelBtn.hidden = true;
        cancelBtn.disabled = false;
      }
      state.lessonCancelRequested = false;
      buttons.forEach((button) => { button.disabled = false; });
    }
  };

  const safeSourceUrl = (value) => {
    const url = String(value || "").trim();
    return /^https?:\/\//i.test(url) ? url : "";
  };

  const renderLessonExtras = (lesson) => {
    const fieldBox = byId("lesson-field-task");
    const task = lesson && lesson.field_task && typeof lesson.field_task === "object" ? lesson.field_task : null;
    if (fieldBox) fieldBox.hidden = !task;
    if (task) {
      setText("lesson-field-task-title", String(task.title || "Field task"));
      setText("lesson-field-task-summary", String(task.summary || ""));
      const stepsBox = byId("lesson-field-task-steps");
      if (stepsBox) {
        clearNode(stepsBox);
        (Array.isArray(task.steps) ? task.steps : []).forEach((step) => stepsBox.appendChild(make("li", { text: String(step) })));
      }
      const tools = Array.isArray(task.tools) ? task.tools : [];
      const toolsBox = byId("lesson-field-task-tools-box");
      if (toolsBox) toolsBox.hidden = !tools.length;
      const toolsList = byId("lesson-field-task-tools");
      if (toolsList) {
        clearNode(toolsList);
        tools.forEach((tool) => toolsList.appendChild(make("li", { text: String(tool) })));
      }
      const taskSafety = Array.isArray(task.safety) ? task.safety : [];
      const safetyBox = byId("lesson-field-task-safety-box");
      if (safetyBox) safetyBox.hidden = !taskSafety.length;
      const safetyList = byId("lesson-field-task-safety");
      if (safetyList) {
        clearNode(safetyList);
        taskSafety.forEach((note) => safetyList.appendChild(make("li", { text: String(note) })));
      }
    }
    const doneBox = byId("lesson-field-task-done");
    if (doneBox && state.fieldTaskLessonId !== String((lesson && lesson.lesson_id) || (lesson && lesson.id) || "")) {
      doneBox.checked = false;
      state.fieldTaskLessonId = String((lesson && lesson.lesson_id) || (lesson && lesson.id) || "");
    }

    const localNote = byId("lesson-local-note");
    const localText = String((lesson && lesson.local_note) || "");
    if (localNote) {
      localNote.textContent = localText;
      localNote.hidden = !localText;
    }

    const workedBox = byId("lesson-worked-example-box");
    const worked = lesson && lesson.worked_example && typeof lesson.worked_example === "object" ? lesson.worked_example : null;
    if (workedBox) workedBox.hidden = !worked;
    if (worked) {
      setText("lesson-worked-title", String(worked.title || "Worked example"));
      setText("lesson-worked-prompt", String(worked.prompt || ""));
      const thinking = byId("lesson-worked-thinking");
      if (thinking) {
        clearNode(thinking);
        (Array.isArray(worked.thinking) ? worked.thinking : []).forEach((step) => thinking.appendChild(make("li", { text: String(step) })));
      }
      const workedAnswer = byId("lesson-worked-answer");
      if (workedAnswer) {
        workedAnswer.textContent = String(worked.answer || "");
        workedAnswer.hidden = !String(worked.answer || "").trim();
      }
      const takeaway = byId("lesson-worked-takeaway");
      if (takeaway) {
        takeaway.textContent = worked.takeaway ? "Takeaway: " + String(worked.takeaway) : "";
        takeaway.hidden = !String(worked.takeaway || "").trim();
      }
    }

    const glossaryBox = byId("lesson-glossary-box");
    const glossary = Array.isArray(lesson && lesson.glossary) ? lesson.glossary : [];
    if (glossaryBox) glossaryBox.hidden = !glossary.length;
    const glossaryList = byId("lesson-glossary");
    if (glossaryList) {
      clearNode(glossaryList);
      glossary.forEach((entry) => {
        if (!entry || typeof entry !== "object") return;
        glossaryList.appendChild(make("dt", { text: String(entry.term || "") }));
        glossaryList.appendChild(make("dd", { text: String(entry.definition || "") }));
      });
    }

    const sourcesBox = byId("lesson-sources-box");
    const sources = Array.isArray(lesson && lesson.sources) ? lesson.sources : [];
    if (sourcesBox) sourcesBox.hidden = !sources.length;
    const sourcesList = byId("lesson-sources");
    if (sourcesList) {
      clearNode(sourcesList);
      sources.forEach((source) => {
        if (typeof source === "string") {
          sourcesList.appendChild(make("li", { text: source }));
        } else if (source && typeof source === "object") {
          const card = make("li", { className: "source-card" });
          const title = String(source.title || source.name || "Source");
          const detail = String(source.detail || "");
          card.appendChild(make("strong", { text: title }));
          if (detail) card.appendChild(make("p", { className: "source-detail", text: detail }));
          const meta = [
            source.publisher ? String(source.publisher) : "",
            source.section ? String(source.section) : "",
            source.edition ? String(source.edition) : ""
          ].filter(Boolean);
          if (meta.length) card.appendChild(make("p", { className: "muted small", text: meta.join(" · ") }));
          const url = safeSourceUrl(source.url);
          if (url) {
            card.appendChild(
              make("a", {
                className: "source-link",
                href: url,
                target: "_blank",
                rel: "noopener noreferrer",
                "aria-label": "Open official source: " + title,
                text: "Open official source"
              })
            );
          }
          if (source.license) card.appendChild(make("p", { className: "muted small", text: "Licence: " + String(source.license) }));
          const dates = [
            source.checked_at ? "Checked " + String(source.checked_at) : "",
            source.review_at ? "Review due " + String(source.review_at) : ""
          ].filter(Boolean).join(" · ");
          if (dates) card.appendChild(make("p", { className: "muted small", text: dates }));
          if (source.attribution) card.appendChild(make("p", { className: "muted small", text: "Credit: " + String(source.attribution) }));
          if (source.local_note) card.appendChild(make("p", { className: "muted small", text: String(source.local_note) }));
          sourcesList.appendChild(card);
        }
      });
    }
  };

  const renderLesson = () => {
    const lesson = state.lesson;
    stopLessonReadAloud("");
    if (!lesson) {
      showLessonEmpty();
      return;
    }
    const empty = byId("lesson-empty");
    const view = byId("lesson-view");
    if (empty) empty.hidden = true;
    if (view) view.hidden = false;
    const checkpoints = checkpointsFor(lesson);
    const total = Math.max(1, checkpoints.length);
    const currentIndex = Math.min(state.stepIndex, total - 1);
    setText("lesson-title", lesson.title || "Learning mission");
    const domainInfo = domainsFrom(state.onboarding || (state.learning && state.learning.domains)).find((item) => String(item.id || item) === String(lesson.domain));
    setText("lesson-domain", (domainInfo && (domainInfo.name || domainInfo.id)) || String(lesson.domain || "Topic").replace(/_/g, " "));
    const source = String(lesson.source_kind || "");
    setText(
      "lesson-source",
      source.includes("quick-start")
        ? "5-minute start mission"
        : source.includes("offline")
          ? "Offline lesson bank"
          : source.includes("ai")
            ? "Local AI lesson"
            : "Interactive lesson"
    );
    const readBtn = byId("lesson-read-btn");
    if (readBtn) readBtn.hidden = false;
    setText("lesson-minutes", lesson.estimated_minutes ? lesson.estimated_minutes + " min" : "");
    setText("lesson-level", "Level " + (lesson.level || 1));
    const templateName = String(lesson.game_title || lesson.game_template || lesson.template || "").replace(/-/g, " ");
    setText("lesson-game", templateName ? "Game: " + templateName : "");
    const fill = byId("lesson-progress");
    if (fill) fill.style.width = Math.round(((state.lessonComplete ? total : currentIndex) / total) * 100) + "%";
    setText("lesson-step-count", state.lessonComplete ? "Mission complete" : "Checkpoint " + (currentIndex + 1) + " of " + total);
    setText("lesson-hook", lesson.hook || "");
    setText("lesson-story", lesson.story || "");

    const objectives = byId("lesson-objectives");
    if (objectives) {
      clearNode(objectives);
      (Array.isArray(lesson.objectives) ? lesson.objectives : []).forEach((item) => objectives.appendChild(make("li", { text: String(item) })));
    }
    const safety = byId("lesson-safety");
    if (safety) {
      clearNode(safety);
      (Array.isArray(lesson.safety) ? lesson.safety : []).forEach((item) => safety.appendChild(make("li", { text: String(item) })));
    }
    const safetyBox = byId("lesson-safety-box");
    if (safetyBox) safetyBox.hidden = !(Array.isArray(lesson.safety) && lesson.safety.length);
    renderLessonExtras(lesson);

    const finalPanel = byId("lesson-final");
    const stepForm = byId("lesson-step-form");
    if (state.lessonComplete) {
      if (finalPanel) finalPanel.hidden = false;
      if (stepForm) stepForm.hidden = true;
      renderLessonReward(lesson);
      return;
    }
    if (finalPanel) finalPanel.hidden = true;
    if (stepForm) stepForm.hidden = false;
    renderCheckpoint(checkpoints[currentIndex], currentIndex, total);
  };

  const renderLessonReward = (lesson) => {
    const reward = lesson.reward && typeof lesson.reward === "object" ? lesson.reward : {};
    const last = state.lastAnswer || {};
    const xp = last.xp_awarded !== undefined ? last.xp_awarded : reward.xp;
    const badge = reward.badge || reward.title || "Mission badge";
    const progress = last.progress ? progressFrom(last.progress) : {};
    const level = progress.level || (progressFrom(state.learning).level) || 1;
    setText("lesson-final-title", "Mission complete: " + (lesson.title || "lesson"));
    let text = "You earned " + (xp || 0) + " XP";
    if (badge) text += " and the badge “" + badge + "”.";
    else text += ".";
    if (level) text += " Level " + level + ".";
    if (progress.streak_days) text += " Streak: " + progress.streak_days + " day(s).";
    if (last.mastery_label) text += " Mastery: " + String(last.mastery_label) + ".";
    if (last.mastery_state === "mastered") text += " You reached Mastered.";
    else if (last.mastery_state === "practiced") text += " Come back after a day for a delayed review to reach Mastered.";
    setText("lesson-final-text", text);
  };

  const CHOICE_STEP_TYPES = [
    "multiple_choice",
    "scenario_choice",
    "true_false",
    "branching_scenario",
    "spot_mistake",
    "manual_lookup"
  ];
  const STEP_TYPE_HINTS = {
    spot_mistake: "Find the choice that breaks the safe habit.",
    branching_scenario: "Pick the safest next branch.",
    manual_lookup: "Use the source cards and the field task to find the safe step."
  };

  const renderChoiceInput = (checkpoint) => {
    const container = byId("lesson-input");
    if (!container) return;
    clearNode(container);
    const options = Array.isArray(checkpoint.options) && checkpoint.options.length
      ? checkpoint.options
      : checkpoint.type === "true_false" ? ["true", "false"] : [];
    options.forEach((option, index) => {
      const id = "lesson-choice-" + index;
      const input = make("input", {
        type: "radio",
        id,
        name: "lesson-choice",
        value: String(option)
      });
      container.appendChild(
        make("label", { className: "choice-line", for: id }, [
          input,
          make("span", { text: String(option) })
        ])
      );
    });
  };

  const renderOrderInput = (checkpoint) => {
    const container = byId("lesson-input");
    if (!container) return;
    clearNode(container);
    state.orderCurrent.forEach((value, index) => {
      container.appendChild(
        make("div", { className: "order-item" }, [
          make("span", { text: String(index + 1) }),
          make("span", { className: "order-text", text: String(value) }),
          make("span", { className: "order-actions" }, [
            make("button", {
              type: "button",
              className: "button small secondary",
              text: "↑",
              "aria-label": "Move item up",
              disabled: index === 0,
              on: { click: () => moveOrderInput(index, -1, checkpoint) }
            }),
            make("button", {
              type: "button",
              className: "button small secondary",
              text: "↓",
              "aria-label": "Move item down",
              disabled: index === state.orderCurrent.length - 1,
              on: { click: () => moveOrderInput(index, 1, checkpoint) }
            })
          ])
        ])
      );
    });
  };

  const moveOrderInput = (index, delta, checkpoint) => {
    const target = index + delta;
    if (target < 0 || target >= state.orderCurrent.length) return;
    const items = state.orderCurrent;
    const temp = items[index];
    items[index] = items[target];
    items[target] = temp;
    renderOrderInput(checkpoint);
  };

  const shuffleGameItems = (items, seedText) => {
    const list = (Array.isArray(items) ? items : []).map((value) => String(value));
    const seedBase = String(seedText || "");
    let seed = 7;
    for (let index = 0; index < seedBase.length; index += 1) {
      seed = (seed * 31 + seedBase.charCodeAt(index)) >>> 0;
    }
    const ranked = list.map((value, index) => ({
      value,
      rank: (seed + (index + 1) * 2654435761) >>> 0,
      index
    }));
    ranked.sort((left, right) => (left.rank === right.rank ? left.index - right.index : left.rank - right.rank));
    const result = ranked.map((entry) => entry.value);
    if (result.length > 1 && result.join("|") === list.join("|")) {
      result.push(result.shift());
    }
    return result;
  };

  const renderMatchInput = (checkpoint) => {
    const container = byId("lesson-input");
    if (!container) return;
    clearNode(container);
    const pairs = (Array.isArray(checkpoint.pairs) ? checkpoint.pairs : [])
      .filter((pair) => pair && typeof pair === "object")
      .map((pair) => ({ left: String(pair.left || ""), right: String(pair.right || "") }))
      .filter((pair) => pair.left && pair.right);
    if (!pairs.length) {
      container.appendChild(make("p", { className: "muted small", text: "This matching game has no clues yet." }));
      return;
    }
    const lefts = pairs.map((pair) => pair.left);
    const matchedCount = lefts.filter((left) => Boolean(state.matchAssign[left])).length;
    const rightValues = shuffleGameItems(pairs.map((pair) => pair.right), String(checkpoint.prompt || "") + lefts.join("|"));
    container.appendChild(make("p", { className: "game-help", text: "Tap a clue on the left, then tap the answer that matches it on the right." }));
    container.appendChild(make("p", { className: "game-progress", "aria-live": "polite", text: "Matched " + matchedCount + " of " + lefts.length }));
    const grid = make("div", { className: "match-grid" });
    const leftColumn = make("div", { className: "match-column" }, [make("h4", { text: "Clues" })]);
    lefts.forEach((left) => {
      const assigned = state.matchAssign[left];
      leftColumn.appendChild(
        make("button", {
          type: "button",
          className: "match-button match-left" + (state.matchActive === left ? " active" : "") + (assigned ? " matched" : ""),
          "aria-pressed": state.matchActive === left ? "true" : "false",
          on: {
            click: () => {
              state.matchActive = left;
              renderMatchInput(checkpoint);
            }
          }
        }, [
          make("span", { text: left }),
          assigned ? make("small", { className: "match-tag", text: "Matched: " + assigned }) : null
        ])
      );
    });
    const rightColumn = make("div", { className: "match-column" }, [make("h4", { text: "Answers" })]);
    rightValues.forEach((right) => {
      const usedBy = Object.keys(state.matchAssign).find((key) => state.matchAssign[key] === right);
      rightColumn.appendChild(
        make("button", {
          type: "button",
          className: "match-button match-right" + (usedBy ? " matched" : ""),
          on: {
            click: () => {
              let target = state.matchActive;
              if (!target) target = lefts.find((left) => !state.matchAssign[left]) || lefts[0];
              Object.keys(state.matchAssign).forEach((key) => {
                if (state.matchAssign[key] === right) delete state.matchAssign[key];
              });
              state.matchAssign[target] = right;
              state.matchActive = lefts.find((left) => !state.matchAssign[left]) || "";
              renderMatchInput(checkpoint);
            }
          }
        }, [
          make("span", { text: right }),
          usedBy ? make("small", { className: "match-tag", text: "Used" }) : null
        ])
      );
    });
    grid.appendChild(leftColumn);
    grid.appendChild(rightColumn);
    container.appendChild(grid);
    container.appendChild(
      make("button", {
        type: "button",
        className: "button small secondary",
        text: "Clear matches",
        on: {
          click: () => {
            state.matchAssign = {};
            state.matchActive = "";
            renderMatchInput(checkpoint);
          }
        }
      })
    );
  };

  const renderSortInput = (checkpoint) => {
    const container = byId("lesson-input");
    if (!container) return;
    clearNode(container);
    const options = Array.isArray(checkpoint.options) ? checkpoint.options.map((item) => String(item)) : [];
    const buckets = Array.isArray(checkpoint.buckets) ? checkpoint.buckets.map((item) => String(item)) : [];
    if (!options.length || !buckets.length) {
      container.appendChild(make("p", { className: "muted small", text: "This sorting game has no items yet." }));
      return;
    }
    const sortedCount = options.filter((item) => Boolean(state.sortAssign[item])).length;
    container.appendChild(make("p", { className: "game-help", text: "Tap the best bucket for each item. Tap again to change your choice." }));
    container.appendChild(make("p", { className: "game-progress", "aria-live": "polite", text: "Sorted " + sortedCount + " of " + options.length }));
    options.forEach((item) => {
      const selected = state.sortAssign[item] || "";
      const row = make("div", { className: "sort-row" }, [make("strong", { className: "sort-text", text: item })]);
      const buttons = make("div", { className: "sort-buckets" });
      buckets.forEach((bucket) => {
        buttons.appendChild(
          make("button", {
            type: "button",
            className: "sort-bucket" + (selected === bucket ? " selected" : ""),
            "aria-pressed": selected === bucket ? "true" : "false",
            text: bucket,
            on: {
              click: () => {
                state.sortAssign[item] = bucket;
                renderSortInput(checkpoint);
              }
            }
          })
        );
      });
      row.appendChild(buttons);
      container.appendChild(row);
    });
  };

  const renderBuildInput = (checkpoint) => {
    const container = byId("lesson-input");
    if (!container) return;
    clearNode(container);
    const options = Array.isArray(checkpoint.options) ? checkpoint.options.map((item) => String(item)) : [];
    const built = Array.isArray(state.buildCurrent) ? state.buildCurrent : [];
    container.appendChild(make("p", { className: "game-help", text: "Tap the right steps in order. Leave out risky shortcuts. Tap a chosen step to remove it." }));
    container.appendChild(make("p", { className: "game-progress", "aria-live": "polite", text: "Steps chosen: " + built.length }));
    const sequence = make("div", { className: "build-sequence" });
    if (!built.length) {
      sequence.appendChild(make("p", { className: "empty-note", text: "Your build is empty. Pick the first safe step below." }));
    }
    built.forEach((item, index) => {
      sequence.appendChild(
        make("button", {
          type: "button",
          className: "build-item",
          "aria-label": "Remove step " + (index + 1),
          on: {
            click: () => {
              state.buildCurrent.splice(index, 1);
              renderBuildInput(checkpoint);
            }
          }
        }, [
          make("span", { className: "build-index", text: String(index + 1) }),
          make("span", { text: item }),
          make("small", { className: "build-remove", text: "remove" })
        ])
      );
    });
    container.appendChild(sequence);
    const pool = make("div", { className: "build-pool" });
    options.forEach((option) => {
      const added = built.includes(option);
      pool.appendChild(
        make("button", {
          type: "button",
          className: "build-option" + (added ? " added" : ""),
          disabled: added,
          text: option,
          on: {
            click: () => {
              if (!state.buildCurrent.includes(option)) state.buildCurrent.push(option);
              renderBuildInput(checkpoint);
            }
          }
        })
      );
    });
    container.appendChild(pool);
  };

  const renderCheckpoint = (checkpoint, index, total) => {
    if (!checkpoint || typeof checkpoint !== "object") return;
    const form = byId("lesson-step-form");
    if (form) form.hidden = false;
    setText("lesson-step-prompt", checkpoint.prompt || "What do you do next?");
    const input = byId("lesson-input");
    if (input) clearNode(input);
    const type = String(checkpoint.type || "multiple_choice");
    if (CHOICE_STEP_TYPES.includes(type)) {
      renderChoiceInput(checkpoint);
      if (input && STEP_TYPE_HINTS[type]) {
        input.appendChild(make("p", { className: "game-help", text: STEP_TYPE_HINTS[type] }));
      }
    } else if (type === "order") {
      const options = Array.isArray(checkpoint.options) ? checkpoint.options.map(String) : [];
      state.orderCurrent = options.slice();
      renderOrderInput(checkpoint);
    } else if (type === "match") {
      state.matchAssign = {};
      state.matchActive = "";
      renderMatchInput(checkpoint);
    } else if (type === "sort") {
      state.sortAssign = {};
      renderSortInput(checkpoint);
    } else if (type === "build") {
      state.buildCurrent = [];
      renderBuildInput(checkpoint);
    } else if (type === "fill_blank") {
      if (input) input.appendChild(make("input", {
        type: "text",
        id: "lesson-text-answer",
        maxlength: "300",
        autocomplete: "off",
        placeholder: "Type the missing word or short answer"
      }));
    } else if (type === "code") {
      if (input) input.appendChild(make("textarea", {
        id: "lesson-text-answer",
        rows: "6",
        maxlength: "4000",
        spellcheck: "false",
        placeholder: "Write your code or check here. It is not run automatically."
      }));
    } else if (type === "plan") {
      if (input) input.appendChild(make("textarea", {
        id: "lesson-text-answer",
        rows: "4",
        maxlength: "2000",
        placeholder: "First step, one tool or material, and your stop rule."
      }));
    } else if (type === "reflection") {
      if (input) input.appendChild(make("textarea", {
        id: "lesson-text-answer",
        rows: "3",
        maxlength: "2000",
        placeholder: "Write your answer in one or two sentences."
      }));
    } else if (type === "teach_back") {
      const rubric = Array.isArray(checkpoint.rubric) ? checkpoint.rubric : [];
      if (input && rubric.length) {
        const rubricBox = make("div", { className: "teach-back-rubric" }, [
          make("strong", { text: "Explain it in your own words" }),
          make("ul", { className: "check-list" }, rubric.map((item) => make("li", { text: String(item) })))
        ]);
        input.appendChild(rubricBox);
      }
      if (input) input.appendChild(make("textarea", {
        id: "lesson-text-answer",
        rows: "4",
        maxlength: "2000",
        placeholder: "Explain the main idea and one safe action in your own words. There is no penalty for a first try."
      }));
    } else {
      if (input) input.appendChild(make("textarea", {
        id: "lesson-text-answer",
        rows: "3",
        maxlength: "2000",
        placeholder: "Write your answer in one or two sentences."
      }));
    }
    const hint = byId("lesson-hint");
    if (hint) {
      hint.textContent = "";
      hint.hidden = true;
    }
    const feedback = byId("lesson-feedback");
    if (feedback) {
      feedback.hidden = true;
      feedback.textContent = "";
      feedback.className = "feedback-box";
    }
    setError("lesson-error", "");
    const submit = byId("lesson-submit");
    if (submit) submit.textContent = "Submit answer";
    state.advanceReady = null;
    if (feedback) feedback.hidden = true;
  };

  const readResponse = (checkpoint) => {
    const type = String(checkpoint.type || "multiple_choice");
    if (CHOICE_STEP_TYPES.includes(type)) {
      const selected = document.querySelector("#lesson-input input[name=lesson-choice]:checked");
      return selected ? selected.value : "";
    }
    if (type === "order") {
      return state.orderCurrent.slice();
    }
    if (type === "match") {
      const pairs = (Array.isArray(checkpoint.pairs) ? checkpoint.pairs : [])
        .filter((pair) => pair && typeof pair === "object")
        .map((pair) => ({ left: String(pair.left || ""), right: String(pair.right || "") }))
        .filter((pair) => pair.left && pair.right);
      return pairs
        .map((pair) => [pair.left, state.matchAssign[pair.left] || ""])
        .filter((entry) => entry[1]);
    }
    if (type === "sort") {
      const options = Array.isArray(checkpoint.options) ? checkpoint.options.map((item) => String(item)) : [];
      return options.map((item) => state.sortAssign[item] || "");
    }
    if (type === "build") {
      return state.buildCurrent.slice();
    }
    const field = byId("lesson-text-answer");
    return field ? field.value.trim() : "";
  };

  const showFeedback = (result) => {
    const feedback = byId("lesson-feedback");
    if (!feedback) return;
    feedback.hidden = false;
    feedback.className = "feedback-box " + (result.correct ? "good" : "bad");
    clearNode(feedback);
    const title = result.correct ? "Correct" : "Not quite yet";
    feedback.appendChild(make("strong", { text: title + (result.xp_awarded ? " · +" + result.xp_awarded + " XP" : "") }));
    if (result.feedback) feedback.appendChild(make("p", { text: String(result.feedback) }));
    if (result.explanation) feedback.appendChild(make("p", { text: String(result.explanation) }));
    if (result.model_answer) {
      feedback.appendChild(
        make("div", { className: "model-answer-box" }, [
          make("strong", { text: "One strong answer" }),
          make("p", { text: String(result.model_answer) }),
          make("p", { className: "muted small", text: "Your own clear words are fine too. Compare the main idea, a safe check and a stop rule." })
        ])
      );
    }
    const rescue = result.rescue && typeof result.rescue === "object" ? result.rescue : null;
    const rescueWorked = rescue && rescue.worked_example && typeof rescue.worked_example === "object" ? rescue.worked_example : null;
    if (rescueWorked) {
      const box = make("div", { className: "rescue-box" });
      box.appendChild(make("strong", { text: String(rescue.title || "Try the worked example") }));
      if (rescueWorked.title) box.appendChild(make("h3", { text: String(rescueWorked.title) }));
      if (rescueWorked.prompt) box.appendChild(make("p", { text: String(rescueWorked.prompt) }));
      const thinking = Array.isArray(rescueWorked.thinking) ? rescueWorked.thinking : [];
      if (thinking.length) {
        box.appendChild(make("h4", { text: "Think it through" }));
        box.appendChild(make("ol", { className: "check-list" }, thinking.map((item) => make("li", { text: String(item) }))));
      }
      if (rescueWorked.answer) box.appendChild(make("p", { className: "worked-answer", text: String(rescueWorked.answer) }));
      if (rescueWorked.takeaway) box.appendChild(make("p", { className: "muted small", text: "Takeaway: " + String(rescueWorked.takeaway) }));
      feedback.appendChild(box);
    }
    if (!result.correct && result.hint) {
      const hint = byId("lesson-hint");
      if (hint) {
        hint.textContent = String(result.hint);
        hint.hidden = false;
      }
    }
  };

  const submitAnswer = async (event) => {
    event.preventDefault();
    setError("lesson-error", "");
    const lesson = state.lesson;
    if (!lesson) return;
    const checkpoints = checkpointsFor(lesson);
    if (state.advanceReady !== null) {
      const next = state.advanceReady;
      state.advanceReady = null;
      state.stepIndex = next;
      renderLesson();
      return;
    }
    if (state.stepIndex >= checkpoints.length) return;
    const checkpoint = checkpoints[state.stepIndex];
    const response = readResponse(checkpoint);
    const responseType = String(checkpoint.type || "multiple_choice");
    if (responseType === "match") {
      const pairs = Array.isArray(checkpoint.pairs) ? checkpoint.pairs : [];
      if (!Array.isArray(response) || response.length < pairs.length) {
        setError("lesson-error", "Connect every clue to an answer first.");
        return;
      }
    } else if (responseType === "sort") {
      if (!Array.isArray(response) || response.some((item) => !String(item || "").trim())) {
        setError("lesson-error", "Put every item into a bucket first.");
        return;
      }
    } else if (responseType === "build") {
      if (!Array.isArray(response) || !response.length) {
        setError("lesson-error", "Pick the steps for your build first.");
        return;
      }
    } else if (Array.isArray(response) ? !response.length : !String(response || "").trim()) {
      setError("lesson-error", "Choose or write an answer first.");
      return;
    }
    const submit = byId("lesson-submit");
    setBusy(submit, true, "Checking…", "Submit answer");
    try {
      const result = await request("/api/learning/answer", {
        method: "POST",
        body: {
          lesson_id: lesson.lesson_id,
          step_index: state.stepIndex,
          response
        },
        timeout: 120000
      });
      state.lastAnswer = result;
      if (result.progress) {
        updateLearnStats(progressFrom(result.progress));
        if (!state.learning) state.learning = {};
        state.learning.progress = progressFrom(result.progress);
      }
      if (result.correct) {
        showFeedback(result);
        const finished = result.completed || state.stepIndex >= checkpoints.length - 1;
        if (finished) {
          setLearnScout("complete", "Good session today. Rest well. Come back when you want.");
          state.lessonComplete = true;
          if (result.completed && result.model_answer) {
            // Keep the final teach-back model answer visible until the learner continues.
            state.advanceReady = checkpoints.length;
            if (submit) submit.textContent = "See mission complete";
          } else {
            state.advanceReady = null;
            renderLesson();
          }
        } else {
          const next = Number.isInteger(result.next_step) ? result.next_step : state.stepIndex + 1;
          state.advanceReady = next;
          setLearnScout("correct", "Nice — you got it.");
          if (submit) submit.textContent = "Next checkpoint";
        }
      } else {
        setLearnScout("wrong", "No problem. Take another look. We will try again.");
        showFeedback(result);
      }
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "The answer could not be checked."));
    } finally {
      const doneLabel =
        state.lessonComplete && state.advanceReady !== null
          ? "See mission complete"
          : state.advanceReady !== null
            ? "Next checkpoint"
            : "Submit answer";
      setBusy(submit, false, "Checking…", doneLabel);
    }
  };

  const addLearnTopic = async (event) => {
    event.preventDefault();
    setError("learn-topic-error", "");
    const title = byId("learn-topic-title") ? byId("learn-topic-title").value.trim() : "";
    const description = byId("learn-topic-description") ? byId("learn-topic-description").value.trim() : "";
    const domain = byId("learn-topic-domain") ? byId("learn-topic-domain").value : "custom";
    if (!title) {
      setError("learn-topic-error", "Enter a topic title first.");
      return;
    }
    const button = event.target.querySelector("button[type=submit]");
    setBusy(button, true, "Adding…", "Add topic");
    try {
      await request("/api/learning/topics", {
        method: "POST",
        body: { title, description, domain },
        timeout: 60000
      });
      if (byId("learn-topic-title")) byId("learn-topic-title").value = "";
      if (byId("learn-topic-description")) byId("learn-topic-description").value = "";
      toast("Topic added to your path.");
      await loadLearning();
    } catch (error) {
      setError("learn-topic-error", friendlyApiError(error, "The topic could not be added."));
    } finally {
      setBusy(button, false, "Adding…", "Add topic");
    }
  };

  const exportLearning = async () => {
    setText("learn-data-note", "Preparing export…");
    try {
      const data = await request("/api/learning/export");
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const link = make("a", { href: url, download: "offgrid-learning.json" });
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setText("learn-data-note", "Export downloaded as offgrid-learning.json.");
    } catch (error) {
      setText("learn-data-note", "");
      setError("lesson-error", friendlyApiError(error, "Learning data could not be exported."));
    }
  };

  const resetLearning = async () => {
    if (!window.confirm("Reset XP, levels, history and topic mastery? Your profile and custom topics stay.")) return;
    setError("lesson-error", "");
    try {
      await request("/api/learning/reset", { method: "POST", body: { confirm: true } });
      state.lesson = null;
      state.lessonComplete = false;
      state.lastAnswer = null;
      if (typeof resetLanguageLesson === "function") resetLanguageLesson();
      setText("learn-data-note", "Progress reset.");
      showLessonEmpty();
      await loadLearning();
      if (typeof loadLanguage === "function") await loadLanguage();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "Progress could not be reset."));
    }
  };

  const deleteLearning = async () => {
    if (state.chatBusy) {
      setError("lesson-error", "Wait for the current chat reply, then delete learning data.");
      return;
    }
    if (!window.confirm("Delete ALL learning data: profile, custom topics, progress, history and saved guide chat? This cannot be undone.")) return;
    if (!window.confirm("Are you sure? Choose OK to permanently delete local learning data.")) return;
    setError("lesson-error", "");
    try {
      await request("/api/learning/delete", { method: "POST", body: { confirm: true } });
      state.lesson = null;
      state.lessonComplete = false;
      state.lastAnswer = null;
      if (typeof resetLanguageLesson === "function") resetLanguageLesson();
      state.chatMessages = [];
      renderHomeChat();
      setText("learn-data-note", "Learning data deleted.");
      showLessonEmpty();
      await loadLearning();
      if (typeof loadLanguage === "function") await loadLanguage();
    } catch (error) {
      setError("lesson-error", friendlyApiError(error, "Learning data could not be deleted."));
    }
  };

  const bindLearn = () => {
    const form = byId("lesson-step-form");
    if (form) form.addEventListener("submit", submitAnswer);
    const hintBtn = byId("lesson-hint-btn");
    if (hintBtn) hintBtn.addEventListener("click", () => {
      const lesson = state.lesson;
      if (!lesson) return;
      const checkpoints = checkpointsFor(lesson);
      const checkpoint = checkpoints[state.stepIndex];
      const hint = byId("lesson-hint");
      if (hint && checkpoint) {
        hint.textContent = checkpoint.hint || "Read the prompt again and choose the safest small step.";
        hint.hidden = false;
      }
    });
    const readBtn = byId("lesson-read-btn");
    if (readBtn) readBtn.addEventListener("click", async () => {
      const setReading = (active) => {
        readBtn.textContent = active ? "Stop reading" : "Read aloud";
        readBtn.setAttribute("aria-pressed", active ? "true" : "false");
      };
      if (state.lessonReading || state.lessonReadBusy) {
        stopLessonReadAloud("Reading stopped.");
        return;
      }
      const lesson = state.lesson;
      if (!lesson) return;
      const checkpoints = checkpointsFor(lesson);
      const showingFinal = state.lessonComplete && state.advanceReady === null;
      const checkpoint = showingFinal ? null : checkpoints[state.stepIndex];
      const parts = [String(lesson.title || "Learning mission"), String(lesson.hook || "")];
      if (checkpoint) {
        parts.push(String(checkpoint.prompt || ""));
        const options = Array.isArray(checkpoint.options) ? checkpoint.options : [];
        if (options.length) parts.push("Choices: " + options.map(String).join("; "));
      } else {
        const finalText = byId("lesson-final-text");
        if (finalText) parts.push(String(finalText.textContent || ""));
      }
      const text = parts.filter(Boolean).join(". ").slice(0, 3000);
      if (!text) return;
      if (typeof requestFieldSpeech !== "function") {
        setText("lesson-read-status", "Local speech is not available. The lesson text is shown above.");
        return;
      }
      const token = Number(state.lessonReadToken || 0) + 1;
      state.lessonReadToken = token;
      state.lessonReadBusy = true;
      setReading(true);
      let callbackFired = false;
      const onFinished = (reason) => {
        if (token !== Number(state.lessonReadToken || 0)) return;
        callbackFired = true;
        state.lessonReading = false;
        state.lessonReadBusy = false;
        setReading(false);
        if (reason === "ended") setText("lesson-read-status", "Finished reading.");
        else if (reason === "error") setText("lesson-read-status", "The local audio could not play. The lesson text is shown above.");
        else setText("lesson-read-status", "");
      };
      setText("lesson-read-status", "Preparing local speech…");
      try {
        const data = await requestFieldSpeech({ text }, true, onFinished);
        if (token !== Number(state.lessonReadToken || 0) || callbackFired) return;
        if (data && data.ok && data.available && (data.audio_base64 || (Array.isArray(data.segments) && data.segments.length))) {
          state.lessonReading = true;
          state.lessonReadBusy = false;
          setText("lesson-read-status", "Playing with local speech.");
        } else {
          state.lessonReading = false;
          state.lessonReadBusy = false;
          setReading(false);
          setText(
            "lesson-read-status",
            String((data && (data.detail || data.reason)) || "Local speech is not available. The lesson text is shown above.")
          );
        }
      } catch (error) {
        if (token !== Number(state.lessonReadToken || 0)) return;
        state.lessonReading = false;
        state.lessonReadBusy = false;
        setReading(false);
        setText("lesson-read-status", friendlyApiError(error, "Local speech could not be prepared."));
      }
    });
    const nextBtn = byId("lesson-next");
    if (nextBtn) nextBtn.addEventListener("click", () => {
      const finishedTopic = state.lesson ? state.lesson.topic_id : null;
      state.lesson = null;
      state.lessonComplete = false;
      state.lastAnswer = null;
      showLessonEmpty();
      loadLearning().then(() => startLesson(finishedTopic || null)).catch((error) => {
        setError("lesson-error", friendlyApiError(error, "The next mission could not start."));
      });
    });
    const againBtn = byId("lesson-again");
    if (againBtn) againBtn.addEventListener("click", () => {
      const topic = state.lesson ? state.lesson.topic_id : null;
      state.lesson = null;
      state.lessonComplete = false;
      startLesson(topic);
    });
    const topicForm = byId("learn-topic-form");
    if (topicForm) topicForm.addEventListener("submit", addLearnTopic);
    const projectForm = byId("learn-project-form");
    if (projectForm) projectForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("learn-project-error", "");
      const name = byId("learn-project-name") ? byId("learn-project-name").value.trim() : "";
      const template = byId("learn-project-template") ? byId("learn-project-template").value : "";
      if (!name && !template) {
        setError("learn-project-error", "Choose a project template or type your own project first.");
        return;
      }
      const body = template ? { project: name, template } : { project: name };
      const submit = projectForm.querySelector("button[type=submit]");
      setBusy(submit, true, "Saving…", "Set project");
      try {
        await request("/api/learning/project", { method: "POST", body, timeout: 30000 });
        toast("Project saved.");
        await loadLearning();
      } catch (error) {
        setError("learn-project-error", friendlyApiError(error, "The project could not be saved."));
      } finally {
        setBusy(submit, false, "Saving…", "Set project");
      }
    });
    const projectClear = byId("learn-project-clear");
    if (projectClear) projectClear.addEventListener("click", async () => {
      setError("learn-project-error", "");
      try {
        await request("/api/learning/project", { method: "POST", body: { project: "" }, timeout: 30000 });
        if (byId("learn-project-name")) byId("learn-project-name").value = "";
        if (byId("learn-project-template")) byId("learn-project-template").value = "";
        toast("Project cleared.");
        await loadLearning();
      } catch (error) {
        setError("learn-project-error", friendlyApiError(error, "The project could not be cleared."));
      }
    });
    const projectTemplate = byId("learn-project-template");
    if (projectTemplate) projectTemplate.addEventListener("change", () => {
      const input = byId("learn-project-name");
      if (!input) return;
      const templates = (state.learning && Array.isArray(state.learning.project_templates)) ? state.learning.project_templates : [];
      const found = templates.find((tpl) => String(tpl.id) === String(projectTemplate.value));
      if (found) input.value = String(found.title || "");
    });
    const practiceBtn = byId("learn-practice-weak");
    if (practiceBtn) practiceBtn.addEventListener("click", practiceWeakGames);
    const practiceStart = byId("learn-practice-start");
    if (practiceStart) practiceStart.addEventListener("click", startPracticeDrill);
    const cancelStart = byId("learn-cancel-start");
    if (cancelStart) cancelStart.addEventListener("click", () => {
      if (!state.lessonStartController) return;
      state.lessonCancelRequested = true;
      cancelStart.disabled = true;
      setText("learn-start-status", "Cancelling lesson start…");
      try { state.lessonStartController.abort(); } catch (ignored) { /* ignore */ }
    });
    const offlineStart = byId("learn-offline-start");
    if (offlineStart) offlineStart.addEventListener("click", () => {
      const last = state.lastLessonRequest;
      if (!last) return;
      startLesson(last.topicId, { gameTemplate: last.gameTemplate, forceOffline: true });
    });
    const refresh = byId("learn-refresh");
    if (refresh) refresh.addEventListener("click", () => loadLearning().catch((error) => toast(friendlyApiError(error, "Learning data could not load."), true)));
    const exportBtn = byId("learn-export");
    if (exportBtn) exportBtn.addEventListener("click", exportLearning);
    const resetBtn = byId("learn-reset");
    if (resetBtn) resetBtn.addEventListener("click", resetLearning);
    const deleteBtn = byId("learn-delete");
    if (deleteBtn) deleteBtn.addEventListener("click", deleteLearning);
    const useAi = byId("learn-use-ai");
    if (useAi) useAi.addEventListener("change", () => {
      const note = byId("learn-ai-note");
      const status = byId("learn-start-status");
      const modelReady = Boolean(state.model && state.model.model_found && state.model.runtime_found);
      if (note) {
        if (useAi.checked) note.textContent = "AI lessons ask the local model for a richer mission. The embedded model loads only when you press Start.";
        else note.textContent = "Offline lesson bank only. No model will load.";
      }
      if (status) {
        if (useAi.checked && !modelReady) status.textContent = "Embedded model is not ready, so the offline lesson bank will be used.";
        else if (!useAi.checked) status.textContent = "";
      }
    });
  };
