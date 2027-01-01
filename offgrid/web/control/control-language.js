/* OffGrid Command Center: offline language lab (phrase drills for many languages). */
"use strict";

  /* ---------------------------------------------------------------- */
  /* Language lab (offline phrase drills)                             */
  /* ---------------------------------------------------------------- */

  const languageTr = (value) =>
    typeof offgridTr === "function" ? offgridTr(value) : value;

  let languagePackBusy = false;

  const languageScoutArt = {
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

  const languageScoutCostumes = {
    emergency: "scout-costume-mechanic.webp",
    travel: "scout-costume-raincoat.webp",
    daily: "scout-costume-teacher.webp",
    casual: "scout-costume-cowboy.webp"
  };

  const languageScoutBubbleText = {
    idle: "Hi, I'm Scout. Pick a phrase set and we'll practice together.",
    greet: "New pack is ready. Let's take a look together.",
    teaching: "I'll show one phrase at a time. No rush.",
    curious: "Let's look at this one together.",
    correct: "Nice — you got it.",
    wrong: "No problem. Take another look. We will try again.",
    proud: "You said it clearly. Proud of you.",
    complete: "Good session today. Rest well. Come back when you want.",
    sleepy: "All done for now. Scout is resting."
  };

  const languageScoutAsset = (value) => {
    const name = String(value || "").split(/[\\/]/).pop();
    return /^[a-z0-9-]+\.webp$/.test(name) ? "./assets/characters/scout/" + name : "";
  };

  const languageScoutStepEcho = () => {
    const lesson = state.languageLesson;
    if (!lesson) return null;
    const steps = languageStepList(lesson);
    const step = steps[Number(state.languageStep || 0)] || {};
    const lang = String(lesson.target_language || languageCourseCode());
    const scenario = lesson.mode === "scenario";
    const text = String(scenario ? (step.answer || step.target_text || "") : (step.target_text || step.answer || ""));
    if (!text) return null;
    return {
      text,
      lang,
      dir: languageDirectionFor(lang, languageCourse())
    };
  };

  const setLanguageScout = (mood, options) => {
    const key = languageScoutArt[mood] ? mood : "idle";
    const opts = options && typeof options === "object" ? options : {};
    const lesson = state.languageLesson && typeof state.languageLesson === "object" ? state.languageLesson : null;
    const scenario = lesson && lesson.scenario && typeof lesson.scenario === "object" ? lesson.scenario : null;
    const costumeName = String(opts.costume || (scenario && key !== "idle" ? scenario.scout_costume : "") || "");
    state.languageScoutMood = key;
    const image = byId("language-scout");
    const card = byId("language-scout-card");
    if (card) {
      card.dataset.mood = key;
      if (costumeName && key !== "idle") card.dataset.costume = costumeName;
      else delete card.dataset.costume;
    }
    if (image) {
      let src = languageScoutArt[key];
      const costume = costumeName ? languageScoutAsset(costumeName) : "";
      const pose = opts.pose ? languageScoutAsset(opts.pose) : "";
      if (key === "idle" && pose) src = pose;
      else if (costume) src = costume;
      if (image.getAttribute("src") !== src) image.setAttribute("src", src);
      image.dataset.mood = key;
      if (costume && key !== "idle") image.dataset.costume = costumeName;
      else delete image.dataset.costume;
    }
    const bubbleText = byId("language-scout-bubble-text");
    if (bubbleText) {
      const rawText = String(opts.bubble || languageScoutBubbleText[key] || languageScoutBubbleText.idle);
      const info = state.language && typeof state.language === "object" ? state.language : {};
      const base = String(state.languageBase || info.base_language || "en").trim().toLowerCase() || "en";
      const strings = window.OffGridI18n && window.OffGridI18n.strings;
      bubbleText.textContent = base === "es" && strings && typeof strings[rawText] === "string"
        ? strings[rawText]
        : languageTr(rawText);
    }
    const echoNode = byId("language-scout-echo");
    if (echoNode) {
      const showEcho = ["teaching", "correct", "proud", "curious"].includes(key);
      const echo = opts.echo === null ? null : (opts.echo && typeof opts.echo === "object" ? opts.echo : (showEcho ? languageScoutStepEcho() : null));
      if (echo && echo.text) {
        echoNode.hidden = false;
        echoNode.textContent = String(echo.text);
        echoNode.setAttribute("dir", String(echo.dir || "ltr"));
        echoNode.setAttribute("lang", String(echo.lang || ""));
      } else {
        echoNode.hidden = true;
        echoNode.textContent = "";
      }
    }
  };

  const languageCourse = () => {
    const info = state.language && typeof state.language === "object" ? state.language : {};
    return info.course && typeof info.course === "object" ? info.course : {};
  };

  const languageCourseCode = () =>
    String(languageCourse().target_language || state.languageCode || "");

  const languageBaseCode = () => {
    const info = state.language && typeof state.language === "object" ? state.language : {};
    return String(state.languageBase || info.base_language || "en").trim().toLowerCase() || "en";
  };

  const languageDirectionFor = (code, fallbackCourse) => {
    const info = state.language && typeof state.language === "object" ? state.language : {};
    const languages = Array.isArray(info.languages) ? info.languages : [];
    const match = languages.find((item) => String((item && item.code) || "") === String(code || ""));
    const raw = (match && match.direction) || (fallbackCourse && fallbackCourse.direction) || "ltr";
    return String(raw) === "rtl" ? "rtl" : "ltr";
  };

  const languageSkillLabel = (skill) => {
    const labels = {
      reading: "Reading",
      writing: "Writing",
      listening: "Listening",
      speaking: "Speaking"
    };
    return languageTr(labels[String(skill || "").toLowerCase()] || "Reading");
  };

  const languageStatusLabel = (row) => {
    const labels = {
      new: "New",
      learning: "Learning",
      mastered: "Mastered",
      due: "Due for review"
    };
    const raw = String((row && row.status) || "new").toLowerCase();
    return languageTr(labels[raw] || "New");
  };

  const languageStepList = (lesson) =>
    Array.isArray(lesson && lesson.steps) ? lesson.steps : [];

  const setLanguageFeedback = (message, kind) => {
    const box = byId("language-feedback");
    if (!box) return;
    clearNode(box);
    if (!message) {
      box.hidden = true;
      box.className = "feedback-box";
      return;
    }
    box.hidden = false;
    box.className = "feedback-box " + (kind === "bad" ? "bad" : "good");
    box.appendChild(make("p", { text: String(message) }));
  };

  const renderLanguageSelector = (info) => {
    const select = byId("language-select");
    if (!select) return;
    const languages = Array.isArray(info && info.languages) ? info.languages : [];
    const course = info && info.course && typeof info.course === "object" ? info.course : {};
    const current = String(course.target_language || (info && info.selected_language) || state.languageCode || "");
    clearNode(select);
    languages.forEach((item) => {
      const code = String((item && item.code) || "");
      if (!code) return;
      const name = String(item.name || code);
      const native = String(item.native_name || "");
      const count = Number(item.phrase_count || 0);
      select.appendChild(make("option", {
        value: code,
        text: name + (native && native !== name ? " (" + native + ")" : "") +
          " · " + count + " " + languageTr("phrases")
      }));
    });
    if (current && languages.some((item) => String((item && item.code) || "") === current)) {
      select.value = current;
    } else if (languages.length) {
      select.value = String(languages[0].code || "");
    }
    select.setAttribute("dir", "ltr");

    const baseSelect = byId("language-base");
    if (!baseSelect) return;
    const bases = Array.isArray(info && info.base_languages) ? info.base_languages : [];
    const currentBase = String((info && info.base_language) || state.languageBase || "en").trim().toLowerCase() || "en";
    clearNode(baseSelect);
    bases.forEach((item) => {
      const code = String((item && item.code) || "");
      if (!code) return;
      const name = String(item.name || code);
      const native = String(item.native_name || "");
      baseSelect.appendChild(make("option", {
        value: code,
        text: name + (native && native !== name && native !== name.toLowerCase() ? " (" + native + ")" : "")
      }));
    });
    if (bases.some((item) => String((item && item.code) || "") === currentBase)) {
      baseSelect.value = currentBase;
    } else if (bases.length) {
      baseSelect.value = String(bases[0].code || "en");
    }
    baseSelect.setAttribute("dir", "ltr");
    state.languageBase = String(baseSelect.value || currentBase);
  };

  const renderLanguagePair = (info) => {
    const node = byId("language-pair-status");
    if (!node) return;
    const pair = info && info.pair && typeof info.pair === "object" ? info.pair : null;
    if (!pair || !pair.target) {
      node.textContent = "";
      return;
    }
    const statusLabels = {
      real: "real",
      partial: "partial",
      "architecture-only": "architecture only",
      "self-pair": "same language"
    };
    const statusLabel = languageTr(statusLabels[String(pair.status || "")] || String(pair.status || ""));
    let text = String(pair.base_name || pair.base || "") + " → " + String(pair.target_name || pair.target || "") +
      " · " + statusLabel + " (" + Number(pair.usable || 0) + " / " + Number(pair.total || 0) +
      " " + languageTr("phrases") + ")";
    if (pair.note) text += " · " + languageTr(String(pair.note));
    node.textContent = text;
  };

  const languagePacksFor = (info) => {
    const payload = info && info.language_packs && typeof info.language_packs === "object"
      ? info.language_packs
      : {};
    return Array.isArray(payload.packs) ? payload.packs : [];
  };

  const languageTierLabel = (pack) => {
    const tiers = Array.isArray(pack && pack.tiers) ? pack.tiers : [];
    const available = tiers
      .filter((item) => item && item.available)
      .map((item) => Number(item.id));
    if (available.length === 1 && available[0] === 1) {
      return languageTr("Tier 1 only") + " (" + languageTr("Tiers 2, 3 and 4 not available yet") + ")";
    }
    if (available.length) return languageTr("Tiers") + " " + available.join(", ");
    return languageTr("No tier available yet");
  };

  const renderLanguageLife = (info) => {
    const container = byId("language-life-first");
    const button = byId("language-start-life");
    if (button) {
      button.textContent = languageTr("Start Life First lesson");
      button.disabled = true;
    }
    if (!container) return;
    clearNode(container);
    const life = info && info.life_first && typeof info.life_first === "object" ? info.life_first : null;
    const ids = life && Array.isArray(life.phrase_ids) ? life.phrase_ids : [];
    const selfPair = Boolean(info && info.pair && info.pair.status === "self-pair");
    if (!life || !ids.length) {
      container.appendChild(make("p", {
        className: "empty-note",
        text: languageTr(selfPair
          ? "Base and target are the same language. Choose a different base language or add another pack to learn this one."
          : "No language is loaded yet. Add a pack to open Life First.")
      }));
      return;
    }
    if (button && !selfPair) button.disabled = false;
    const sourceText = life.source === "owner-profile"
      ? languageTr("Based on your saved local profile.")
      : languageTr("Using sensible off-grid and travel defaults. Add your local profile to tune this.");
    const priorities = Array.isArray(life.priorities) ? life.priorities : [];
    const priorityList = priorities.length
      ? make("ul", { className: "reason-list language-life-priorities" }, priorities.map((item) => {
          const status = item.status === "gap"
            ? languageTr("gap") + (item.gap_note ? ": " + String(item.gap_note) : "")
            : String((item.phrase_ids || []).length) + " " + languageTr("phrases");
          return make("li", {
            text: languageTr(String(item.label || item.id || "")) + " · " + status +
              (item.reason ? " — " + String(item.reason) : "")
          });
        }))
      : null;
    container.appendChild(make("div", { className: "list-item language-life-card" }, [
      make("div", { className: "item-main" }, [
        make("strong", { text: languageTr(String(life.title || "Life First")) }),
        make("span", {
          className: "item-detail",
          text: [
            String(life.subtitle || ""),
            sourceText,
            String(Number(life.phrases || ids.length)) + " " + languageTr("phrases")
          ].filter(Boolean).join(" · ")
        }),
        priorityList
      ].filter(Boolean))
    ]));
    const gaps = Array.isArray(life.gaps) ? life.gaps : [];
    if (gaps.length) {
      container.appendChild(make("p", {
        className: "muted small language-life-gaps",
        text: languageTr("Still missing") + ": " + gaps.join(" ")
      }));
    }
  };

  const renderLanguageScenarios = (info) => {
    const container = byId("language-scenarios");
    const countsNode = byId("language-scenario-counts");
    if (!container) return;
    clearNode(container);
    if (countsNode) countsNode.textContent = "";
    const payload = info && info.scenarios && typeof info.scenarios === "object" ? info.scenarios : null;
    const registers = payload && Array.isArray(payload.registers) ? payload.registers.slice() : [];
    if (!registers.length) {
      container.appendChild(make("p", {
        className: "empty-note",
        text: languageTr("No scenario is available for this language yet.")
      }));
      return;
    }
    const order = { emergency: 0, travel: 1, daily: 2, casual: 3 };
    registers.sort((left, right) => {
      const a = Object.prototype.hasOwnProperty.call(order, left && left.id) ? order[left.id] : 9;
      const b = Object.prototype.hasOwnProperty.call(order, right && right.id) ? order[right.id] : 9;
      return a - b;
    });
    if (countsNode) {
      countsNode.textContent = languageTr("Scenarios") + ": " + registers.map((reg) => {
        const label = languageTr(String((reg && reg.label) || (reg && reg.id) || ""));
        const count = Number((reg && reg.count) || 0);
        return label + ": " + count + ((reg && reg.available === false) ? " (" + languageTr("locked") + ")" : "");
      }).join(" · ");
    }
    registers.forEach((reg) => {
      const registerId = String((reg && reg.id) || "");
      const label = languageTr(String((reg && reg.label) || registerId));
      const count = Number((reg && reg.count) || 0);
      const available = Boolean(reg && reg.available) && count > 0;
      const scenarios = reg && Array.isArray(reg.scenarios) ? reg.scenarios : [];
      const main = [
        make("strong", { text: label }),
        make("span", { className: "item-detail", text: languageTr(String((reg && reg.summary) || "")) })
      ];
      if (!available && reg && reg.locked_reason) {
        main.push(make("span", { className: "muted small language-scenario-locked", text: languageTr(String(reg.locked_reason)) }));
      }
      if (available && scenarios.length) {
        main.push(make("div", { className: "language-scenario-list" }, scenarios.map((scenario) => {
          const id = String((scenario && scenario.id) || "");
          const meta = [
            languageTr(String((scenario && scenario.summary) || "")),
            languageTr("You play") + ": " + String((scenario && scenario.learner_role) || "learner"),
            languageTr("Scout plays") + ": " + String((scenario && scenario.npc_role) || "guide"),
            String(Number((scenario && scenario.turn_count) || 0)) + " " + languageTr("turns")
          ].filter(Boolean).join(" · ");
          return make("div", { className: "language-scenario-card", dataset: { scenarioId: id } }, [
            make("strong", { text: languageTr(String((scenario && scenario.title) || id)) }),
            make("span", { className: "item-detail", text: meta }),
            make("button", {
              type: "button",
              className: "button small secondary language-scenario-play",
              text: languageTr("Play scenario"),
              dataset: { scenarioId: id },
              on: { click: () => startLanguageLesson("scenario", id) }
            })
          ]);
        })));
      }
      const badge = available
        ? make("span", { className: "badge info", text: String(count) + " " + languageTr("scenarios") })
        : make("span", {
            className: "badge warn",
            text: languageTr("Locked") + " · " + languageTr("Tier") + " " + Number((reg && reg.unlock_tier) || 2)
          });
      container.appendChild(make("article", {
        className: "list-item language-scenario-register" + (available ? "" : " locked"),
        dataset: { register: registerId }
      }, [make("div", { className: "item-main" }, main), badge]));
    });
  };

  const renderLanguageTiers = (info) => {
    const container = byId("language-tiers");
    if (!container) return;
    clearNode(container);
    const report = info && info.tiers_report && typeof info.tiers_report === "object" ? info.tiers_report : null;
    const course = languageCourse();
    const tiers = Array.isArray(course.tiers) ? course.tiers : [];
    if (!tiers.length) {
      container.appendChild(make("p", {
        className: "empty-note",
        text: languageTr("No tier report is loaded yet.")
      }));
      return;
    }
    const counts = report && report.counts && typeof report.counts === "object" ? report.counts : {};
    const formatCounts = (value) => {
      if (value === undefined || value === null) return "";
      if (typeof value === "object") {
        return Object.keys(value).map((key) => key + ": " + value[key]).join(", ");
      }
      return String(value);
    };
    tiers.forEach((tier) => {
      const id = Number(tier.id || 0);
      const available = Boolean(tier.available);
      const present = Boolean(tier.content_present);
      const status = available
        ? languageTr("Available")
        : (present ? languageTr("Content present, practice not available") : languageTr("Not available yet"));
      const details = [make("span", {
        className: "item-detail",
        text: [status, tier.note ? String(tier.note) : ""].filter(Boolean).join(" · ")
      })];
      const countText = formatCounts(counts[String(id)] || counts[id]);
      if (countText) details.push(make("span", { className: "muted small", text: countText }));
      container.appendChild(make("div", { className: "list-item language-tier-row", dataset: { tier: id } }, [
        make("div", { className: "item-main" }, [
          make("strong", { text: languageTr("Tier") + " " + id + " · " + languageTr(String(tier.title || "")) }),
          ...details
        ]),
        make("span", {
          className: "badge " + (available ? "info" : "warn"),
          text: available ? languageTr("Available") : languageTr("Not yet")
        })
      ]));
    });
    if (report && report.next_tier) {
      const missing = report.missing_for_next_tier ? String(report.missing_for_next_tier) : "";
      container.appendChild(make("p", {
        className: "muted small language-tier-next",
        text: languageTr("Next tier") + ": " + languageTr("Tier") + " " + Number(report.next_tier) +
          (missing ? " — " + missing : "")
      }));
    }
  };

  const renderLanguageHonesty = (info) => {
    const container = byId("language-honesty-flags");
    if (!container) return;
    clearNode(container);
    const honesty = info && info.honesty && typeof info.honesty === "object" ? info.honesty : {};
    const flags = Array.isArray(honesty.flags) ? honesty.flags : [];
    const course = languageCourse();
    const languageName = String(course.target_language_name || info.selected_language || course.target_language || "");
    flags.forEach((flag) => {
      const label = languageTr(String((flag && flag.label) || (flag && flag.id) || ""));
      const text = label + ": " + languageTr("unverified for") + " " + languageName;
      container.appendChild(make("span", {
        className: "language-honesty-flag",
        text: text,
        title: String((flag && flag.note) || "")
      }));
    });
  };

  const setLanguagePacks = async (code, install) => {
    if (languagePackBusy) return;
    const info = state.language && typeof state.language === "object" ? state.language : {};
    const packs = languagePacksFor(info);
    const selected = packs
      .filter((item) => Boolean(item.installed))
      .map((item) => String(item.code || ""));
    if (install) {
      if (!selected.includes(code)) selected.push(code);
    } else {
      const index = selected.indexOf(code);
      if (index >= 0) selected.splice(index, 1);
    }
    setError("language-error", "");
    const status = byId("language-pack-status");
    if (status) status.textContent = languageTr("Updating language packs…");
    const packButtons = () => {
      const list = byId("language-pack-list");
      return list ? Array.from(list.querySelectorAll("button")) : [];
    };
    languagePackBusy = true;
    packButtons().forEach((button) => {
      button.disabled = true;
    });
    const currentCode = languageCourseCode();
    try {
      await request("/api/language-packs", { method: "POST", body: { selected } });
      let wanted = currentCode;
      if (!install && currentCode === code) {
        resetLanguageLesson();
        state.languageCode = "";
        wanted = "";
      }
      await loadLanguage(wanted || undefined);
      if (install) setLanguageScout("greet");
      if (status) {
        status.textContent = languageTr(
          install ? "Language pack added." : "Language pack removed. Your progress is saved."
        );
      }
    } catch (error) {
      if (status) status.textContent = "";
      setError("language-error", friendlyApiError(error, "Language packs could not update."));
    } finally {
      languagePackBusy = false;
      packButtons().forEach((button) => {
        button.disabled = false;
      });
    }
  };

  const renderLanguagePacks = (info) => {
    const container = byId("language-pack-list");
    if (!container) return;
    clearNode(container);
    const packs = languagePacksFor(info);
    if (!packs.length) {
      container.appendChild(make("p", {
        className: "empty-note",
        text: languageTr("No language packs are available.")
      }));
      return;
    }
    packs.forEach((pack) => {
      const code = String(pack.code || "");
      const installed = Boolean(pack.installed);
      const base = Boolean(pack.is_base) || (info && String(info.language_packs && info.language_packs.install_language || "") === code && !installed);
      const detail = [
        String(pack.size_text || ""),
        languageTierLabel(pack),
        installed ? languageTr("Installed") : languageTr("Not installed")
      ];
      if (base) detail.push(languageTr("Base language"));
      const row = make("div", { className: "list-item language-pack-row" + (base ? " language-pack-base" : "") }, [
        make("div", { className: "item-main" }, [
          make("strong", {
            text: String(pack.name || code) +
              (pack.native_name && pack.native_name !== pack.name
                ? " (" + String(pack.native_name) + ")"
                : ""),
            dir: "ltr"
          }),
          make("span", {
            className: "item-detail",
            text: detail.join(" · ")
          })
        ]),
        make("div", { className: "item-actions" }, [
          make("button", {
            type: "button",
            className: "button small " + (installed ? "secondary" : "primary"),
            text: languageTr(installed ? "Remove pack" : "Add pack"),
            dataset: { packCode: code, packAction: installed ? "remove" : "add" },
            on: { click: () => setLanguagePacks(code, !installed) }
          })
        ])
      ]);
      container.appendChild(row);
    });
  };

  const renderLanguageGroups = (data) => {
    const container = byId("language-groups");
    if (!container) return;
    clearNode(container);
    const groups = Array.isArray(data && data.groups) ? data.groups : [];
    const units = Array.isArray(data && data.units) ? data.units : [];
    if (!groups.length) {
      container.appendChild(make("p", {
        className: "empty-note",
        text: languageTr("No phrases loaded yet.")
      }));
      return;
    }
    groups.forEach((group) => {
      const title = languageTr(String(group.label || group.id || "Group"));
      const meta = [
        languageTr("Mastered") + " " + Number(group.mastered || 0) + " / " + Number(group.total || 0),
        languageTr("Due for review") + " " + Number(group.due || 0)
      ].join(" · ");
      const unit = units.find((item) => String(item.id || "") === String(group.id || ""));
      const lessons = unit && Array.isArray(unit.lessons) ? unit.lessons : [];
      const lessonPath = lessons.length
        ? make("ul", { className: "reason-list language-lesson-path" }, lessons.map((lesson, index) =>
            make("li", {
              text: title + " " + (index + 1) + " · " + Number(lesson.mastered || 0) + " / " +
                Number(lesson.phrase_count || 0) + " " + languageTr("mastered")
            })
          ))
        : null;
      container.appendChild(make("div", { className: "list-item" }, [
        make("div", { className: "item-main" }, [
          make("strong", { text: title }),
          make("span", { className: "item-detail", text: meta }),
          lessonPath
        ]),
        make("div", { className: "item-actions" }, [
          make("button", {
            type: "button",
            className: "button small secondary",
            text: languageTr("Practice phrases"),
            on: { click: () => startLanguageLesson("group", String(group.id || "")) }
          })
        ])
      ]));
    });
  };

  const languageLessonTitle = (lesson) => {
    const info = state.language && typeof state.language === "object" ? state.language : {};
    const groups = Array.isArray(info.groups) ? info.groups : [];
    if (lesson && lesson.mode === "scenario") {
      const scenario = lesson.scenario && typeof lesson.scenario === "object" ? lesson.scenario : {};
      if (scenario.title) return languageTr(String(scenario.title));
    }
    if (lesson && lesson.mode === "group") {
      const group = groups.find((item) => String(item.id || "") === String(lesson.group || ""));
      if (group) {
        return languageTr(String(group.label || "")) + " " + languageTr("practice");
      }
    }
    return languageTr(String((lesson && lesson.title) || "Phrase lesson"));
  };

  const renderLanguageMastery = (data) => {
    const container = byId("language-mastery");
    if (!container) return;
    clearNode(container);
    const records = Array.isArray(data && data.records) ? data.records : [];
    const course = data && data.course && typeof data.course === "object" ? data.course : {};
    const langCode = String(course.target_language || "");
    const dir = languageDirectionFor(langCode, course);
    if (!records.length) {
      container.appendChild(make("p", {
        className: "empty-note",
        text: languageTr("No phrases loaded yet.")
      }));
      return;
    }
    records.forEach((row) => {
      const percent = Math.max(0, Math.min(100, Math.round(Number(row.mastery_percent || 0))));
      const status = languageStatusLabel(row);
      const detail = [
        languageTr(String(row.group_label || row.group || "")),
        status,
        percent + "%",
        languageTr("mesh text") + " " + Number(row.mesh_bytes || 0) + "/" + Number(row.mesh_limit_bytes || 200) + " " + languageTr("UTF-8 bytes")
      ].join(" · ");
      const targetText = String(row.target || row.es || row.id || "");
      const baseText = String(row.base_text || row.en || "");
      const baseCode = String(row.base_language || (data && data.base_language) || "en");
      const baseDir = baseCode === "ar" || baseCode === "ur" ? "rtl" : "ltr";
      container.appendChild(make("article", { className: "list-item language-phrase" }, [
        make("div", { className: "item-main" }, [
          make("strong", { text: targetText, dir: dir, lang: langCode }),
          make("span", { className: "item-detail", text: baseText, dir: baseDir, lang: baseCode }),
          make("span", { className: "muted small", text: detail }),
          make("div", { className: "mastery-track", "aria-hidden": "true" }, [
            make("div", { className: "mastery-fill", style: "width: " + percent + "%" })
          ])
        ]),
        make("span", { className: "badge " + (row.due ? "warn" : "info"), text: status })
      ]));
    });
  };

  const renderLanguage = (data) => {
    const info = data && typeof data === "object" ? data : {};
    state.language = info;
    const course = info.course && typeof info.course === "object" ? info.course : {};
    const hasLanguage = Boolean(course.target_language);
    const code = String(course.target_language || info.selected_language || state.languageCode || "");
    state.languageCode = code;
    state.languageBase = String(info.base_language || state.languageBase || "en").trim().toLowerCase() || "en";
    renderLanguageSelector(info);
    renderLanguagePair(info);
    renderLanguageLife(info);
    renderLanguageScenarios(info);
    renderLanguagePacks(info);
    renderLanguageTiers(info);
    renderLanguageHonesty(info);
    const emptyNode = byId("language-empty");
    if (emptyNode) emptyNode.hidden = hasLanguage;
    const progress = info.progress || {};
    const streak = Number(progress.streak_days || 0);
    setText("language-streak", streak + " " + languageTr(streak === 1 ? "day" : "days"));
    const mastery = info.mastery || {};
    setText("language-mastered", Number(mastery.mastered || 0) + " / " + Number(mastery.total || 0));
    setText("language-due", String(mastery.due || 0));
    const daily = info.daily || {};
    setText(
      "language-daily",
      Number(daily.lessons_completed || 0) + " / " + Number(daily.target || 1)
    );
    const selfPair = Boolean(info.pair && info.pair.status === "self-pair");
    const dailyBtn = byId("language-start-daily");
    if (dailyBtn) dailyBtn.disabled = !hasLanguage || selfPair;
    const reviewBtn = byId("language-start-review");
    if (reviewBtn) {
      const due = Number(mastery.due || 0);
      reviewBtn.disabled = !hasLanguage || selfPair || due <= 0;
      reviewBtn.title = due > 0
        ? languageTr("Practice phrases due for review.")
        : languageTr("No phrases are due for review yet.");
    }
    const honesty = info.honesty || {};
    if (honesty.phone_note) setText("language-honesty", languageTr(String(honesty.phone_note)));
    const phrasebook = info.phrasebook || {};
    const mesh = info.mesh_text || {};
    const pieces = [];
    if (!hasLanguage) {
      pieces.push(languageTr("No language selected."));
    } else if (code === "es" || code === "en") {
      pieces.push(languageTr("Source: the human-written OffGrid phrasebook."));
      pieces.push(String(phrasebook.phrases || 0) + " " + languageTr("phrases"));
      pieces.push(languageTr("reviewed") + " " + String(course.phrasebook_reviewed_at || phrasebook.reviewed_at || ""));
    } else {
      pieces.push(languageTr("Source: the OffGrid phrasebook."));
      const languageName = String(course.target_language_name || "");
      const nativeName = String(course.native_name || "");
      if (languageName) pieces.push(languageName + (nativeName ? " (" + nativeName + ")" : ""));
      pieces.push(
        String(phrasebook.phrases || 0) + " " + languageTr("of") + " " +
        String(phrasebook.total || 0) + " " + languageTr("phrases")
      );
      pieces.push(languageTr("starter set"));
      pieces.push(languageTr("not reviewed by a native speaker"));
    }
    if (hasLanguage) {
      pieces.push(languageTr("mesh text") + " " + Number(mesh.max_bytes || 200) + " " + languageTr("UTF-8 bytes"));
    }
    setText("language-source-note", pieces.join(" · "));
    renderLanguageGroups(info);
    renderLanguageMastery(info);
    const active = info.active_lesson;
    if (
      active && typeof active === "object" && active.lesson &&
      !active.completed && !state.languageLesson
    ) {
      state.languageLesson = active.lesson;
      if (active.lesson.target_language) state.languageCode = String(active.lesson.target_language);
      state.languageLessonId = String(active.lesson_id || active.lesson.lesson_id || "");
      state.languageAnswers = active.answers && typeof active.answers === "object" ? active.answers : {};
      state.languageStep = nextLanguageStep(state.languageLesson, state.languageAnswers);
      state.languageLastResult = null;
      renderLanguageStep();
    }
    if (!state.languageLesson) {
      if (!hasLanguage) {
        setLanguageScout("idle");
      } else if (daily && daily.done_today) {
        setLanguageScout("sleepy");
      } else {
        const life = info.life_first && typeof info.life_first === "object" ? info.life_first : null;
        const pose = life && life.source === "owner-profile" ? life.scout_pose : "";
        setLanguageScout("idle", pose && pose !== "scout-master-fixed-eyes.webp" ? { pose } : null);
      }
    }
  };

  const loadLanguage = async (code, base) => {
    try {
      const wanted = String(code || state.languageCode || "").trim().toLowerCase();
      const baseWanted = String(base === undefined ? (state.languageBase || "") : base).trim().toLowerCase();
      let path = "/api/language";
      if (wanted) {
        path = "/api/language?lang=" + encodeURIComponent(wanted) +
          (baseWanted ? "&base=" + encodeURIComponent(baseWanted) : "");
      } else if (baseWanted) {
        path = "/api/language?base=" + encodeURIComponent(baseWanted);
      }
      const data = await request(path);
      renderLanguage(data);
    } catch (error) {
      setError("language-error", friendlyApiError(error, "Language drills could not load."));
    }
  };

  const nextLanguageStep = (lesson, answers) => {
    const steps = languageStepList(lesson);
    const stored = answers && typeof answers === "object" ? answers : {};
    for (let index = 0; index < steps.length; index += 1) {
      const entry = stored[String(index)];
      if (!entry || entry.correct !== true) return index;
    }
    return Math.max(0, steps.length - 1);
  };

  const lockLanguageInputs = () => {
    const optionsBox = byId("language-options");
    if (optionsBox) {
      optionsBox.querySelectorAll("button").forEach((button) => {
        button.disabled = true;
      });
    }
    const input = byId("language-write-input");
    if (input) input.disabled = true;
    const writeBtn = byId("language-write-submit");
    if (writeBtn) writeBtn.disabled = true;
    ["language-reveal", "language-said", "language-try-again"].forEach((id) => {
      const button = byId(id);
      if (button) button.disabled = true;
    });
  };

  const renderLanguageStep = () => {
    const lesson = state.languageLesson;
    const panel = byId("language-lesson");
    if (!lesson || !panel) return;
    const steps = languageStepList(lesson);
    const index = Math.max(0, Math.min(Number(state.languageStep || 0), steps.length - 1));
    state.languageStep = index;
    const step = steps[index] || {};
    const skill = String(step.skill || "reading").toLowerCase();
    const langCode = String(lesson.target_language || languageCourseCode());
    const dir = languageDirectionFor(langCode, languageCourse());
    const baseCode = String(lesson.base_language || languageBaseCode() || "en").toLowerCase();
    const baseDir = baseCode === "ar" || baseCode === "ur" ? "rtl" : "ltr";
    const scenario = lesson.scenario && typeof lesson.scenario === "object" ? lesson.scenario : null;
    const costume = scenario
      ? String(scenario.scout_costume || languageScoutCostumes[String(scenario.register || "")] || "")
      : "";
    const npcLang = String(step.npc_language || baseCode || "en").toLowerCase();
    const npcDir = npcLang === "ar" || npcLang === "ur" ? "rtl" : "ltr";
    setLanguageScout("teaching", costume ? { costume } : null);
    panel.hidden = false;
    setText("language-lesson-title", languageLessonTitle(lesson));
    setText("language-skill", languageSkillLabel(skill));
    setText("language-progress-label", (index + 1) + " " + languageTr("of") + " " + steps.length);
    const fill = byId("language-progress");
    if (fill) {
      fill.style.width = Math.round(((index + 1) / Math.max(1, steps.length)) * 100) + "%";
    }
    const reading = skill === "reading";
    const scenarioReading = reading && Boolean(scenario && lesson.mode === "scenario");
    let promptText = languageTr(String(step.prompt || ""));
    if (scenarioReading && step.npc_fallback) {
      promptText += " " + languageTr("The non-player line is in English because a base-language script is not available yet.");
    }
    setText("language-prompt", promptText);
    const sourceNode = byId("language-source");
    setText(
      "language-source",
      scenarioReading
        ? String(step.npc_text || step.source_text || step.target_text || "")
        : (reading ? String(step.target_text || "") : String(step.source_text || ""))
    );
    if (sourceNode) {
      if (scenarioReading) {
        sourceNode.setAttribute("dir", npcDir);
        sourceNode.setAttribute("lang", npcLang);
      } else {
        sourceNode.setAttribute("dir", reading ? dir : baseDir);
        sourceNode.setAttribute("lang", reading ? langCode : baseCode);
      }
    }
    const sayNode = byId("language-say");
    setText(
      "language-say",
      step.say ? languageTr("Pronunciation guide") + ": " + String(step.say) : ""
    );
    if (sayNode) {
      sayNode.setAttribute("dir", "ltr");
      sayNode.setAttribute("lang", "en");
    }
    const meshNote = byId("language-mesh-note");
    if (meshNote) {
      if (skill === "writing") {
        meshNote.hidden = false;
        meshNote.textContent = languageTr("Fits in one mesh text") + ": " +
          Number(step.mesh_bytes || 0) + " / " + Number(step.mesh_limit_bytes || 200) +
          " " + languageTr("UTF-8 bytes") + ".";
      } else {
        meshNote.hidden = true;
        meshNote.textContent = "";
      }
    }
    const audioBox = byId("language-audio-box");
    if (audioBox) audioBox.hidden = skill !== "listening";
    setText("language-audio-status", "");
    const revealText = byId("language-reveal-text");
    if (revealText) {
      revealText.hidden = true;
      revealText.textContent = String(step.target_text || "");
      revealText.setAttribute("dir", dir);
      revealText.setAttribute("lang", langCode);
    }
    const optionsBox = byId("language-options");
    if (optionsBox) {
      clearNode(optionsBox);
      const options = Array.isArray(step.options) ? step.options : [];
      if (skill === "reading" || skill === "listening") {
        const targetOptions = skill === "listening" || (scenario && String(step.target_language || "") === langCode && skill !== "reading");
        const scenarioOptions = Boolean(scenario && lesson.mode === "scenario");
        const optionsTarget = targetOptions || scenarioOptions;
        optionsBox.hidden = false;
        options.forEach((option) => {
          optionsBox.appendChild(make("button", {
            type: "button",
            className: "button small secondary language-option",
            text: String(option),
            dir: optionsTarget ? dir : baseDir,
            lang: optionsTarget ? langCode : baseCode,
            on: { click: () => submitLanguageAnswer(String(option)) }
          }));
        });
      } else {
        optionsBox.hidden = true;
      }
    }
    const writeForm = byId("language-write-form");
    if (writeForm) {
      writeForm.hidden = skill !== "writing";
      const input = byId("language-write-input");
      if (input) {
        input.value = "";
        input.disabled = false;
        input.setAttribute("dir", dir);
        input.setAttribute("lang", langCode);
      }
      const writeBtn = byId("language-write-submit");
      if (writeBtn) writeBtn.disabled = false;
    }
    const speakBox = byId("language-speak-box");
    if (speakBox) {
      speakBox.hidden = skill !== "speaking";
      ["language-reveal", "language-said", "language-try-again"].forEach((id) => {
        const button = byId(id);
        if (button) button.disabled = false;
      });
    }
    setLanguageFeedback("", "");
    const next = byId("language-next");
    if (next) {
      next.hidden = true;
      next.disabled = false;
      next.textContent = languageTr("Next phrase");
      next.dataset.nextStep = "";
      next.dataset.completed = "";
    }
    setError("language-error", "");
  };

  const startLanguageLesson = async (mode, group) => {
    setError("language-error", "");
    setLanguageFeedback("", "");
    const status = byId("language-status");
    if (status) status.textContent = languageTr("Building offline phrase drills…");
    const modeKey = String(mode || "daily");
    const body = {
      mode: modeKey,
      language: String(state.languageCode || languageCourseCode()),
      base: languageBaseCode()
    };
    if (modeKey === "scenario") {
      if (group) body.scenario = String(group);
    } else if (group) {
      body.group = String(group);
    }
    const dailyBtn = byId("language-start-daily");
    const reviewBtn = byId("language-start-review");
    const lifeBtn = byId("language-start-life");
    if (dailyBtn) dailyBtn.disabled = true;
    if (reviewBtn) reviewBtn.disabled = true;
    if (lifeBtn) lifeBtn.disabled = true;
    try {
      const data = await request("/api/language/start", {
        method: "POST",
        body,
        timeout: 30000
      });
      if (!data || !Array.isArray(data.steps) || !data.steps.length) {
        throw new Error("The language drill returned no steps.");
      }
      state.languageLesson = data;
      state.languageLessonId = String(data.lesson_id || "");
      state.languageAnswers = {};
      state.languageStep = 0;
      state.languageLastResult = null;
      if (data.target_language) state.languageCode = String(data.target_language);
      if (data.base_language) state.languageBase = String(data.base_language);
      if (status) status.textContent = "";
      renderLanguageStep();
      const panel = byId("language-lesson");
      if (panel && typeof panel.scrollIntoView === "function") {
        try { panel.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (ignored) { /* ignore */ }
      }
    } catch (error) {
      const message = friendlyApiError(error, "The language drill could not start.");
      if (status) status.textContent = "";
      setError("language-error", message);
      toast(message, true);
      if (state.language) renderLanguage(state.language);
    } finally {
      const hasLanguage = Boolean(languageCourseCode());
      if (dailyBtn) dailyBtn.disabled = !hasLanguage;
      if (reviewBtn) reviewBtn.disabled = !hasLanguage || Number((state.language && state.language.mastery || {}).due || 0) <= 0;
      if (lifeBtn) {
        const ids = state.language && state.language.life_first && state.language.life_first.phrase_ids;
        lifeBtn.disabled = !hasLanguage || !Array.isArray(ids) || !ids.length;
      }
    }
  };

  const submitLanguageAnswer = async (response) => {
    const lesson = state.languageLesson;
    if (!lesson) return;
    const lessonId = String(state.languageLessonId || lesson.lesson_id || "");
    const index = Number(state.languageStep || 0);
    setError("language-error", "");
    try {
      const result = await request("/api/language/answer", {
        method: "POST",
        body: {
          lesson_id: lessonId,
          step_index: index,
          response: String(response === undefined || response === null ? "" : response)
        },
        timeout: 30000
      });
      if (result && result.phrase) {
        if (!state.languageAnswers) state.languageAnswers = {};
        state.languageAnswers[String(index)] = { correct: Boolean(result.correct) };
      }
      if (result && result.progress) {
        const info = state.language && typeof state.language === "object" ? state.language : {};
        info.progress = { ...(info.progress || {}), ...result.progress };
        if (info.mastery && typeof result.progress.mastered === "number") {
          info.mastery.mastered = result.progress.mastered;
          info.mastery.due = result.progress.due;
        }
        info.mastery = info.mastery || {};
        info.mastery.total = info.mastery.total || result.progress.total || 0;
        state.language = info;
        const streak = Number(result.progress.streak_days || 0);
        setText("language-streak", streak + " " + languageTr(streak === 1 ? "day" : "days"));
        setText("language-mastered", Number(info.mastery.mastered || 0) + " / " + Number(info.mastery.total || result.progress.total || 0));
        setText("language-due", String(info.mastery.due || 0));
        const daily = result.progress.daily || {};
        setText(
          "language-daily",
          Number(daily.lessons_completed || 0) + " / " + Number(daily.target || 1)
        );
        if (typeof updateLearnStats === "function") updateLearnStats(result.progress);
      }
      const parts = [];
      if (result && result.feedback) parts.push(String(result.feedback));
      if (result && result.accent_note) parts.push(String(result.accent_note));
      if (result && result.explanation) parts.push(String(result.explanation));
      if (result && result.hint && !result.correct) parts.push(String(result.hint));
      if (result && result.correct) {
        setLanguageFeedback(parts.join(" "), "good");
        const mastered = Boolean(result.phrase && String(result.phrase.status || "") === "mastered");
        setLanguageScout(result.completed ? "complete" : (mastered ? "proud" : "correct"));
        lockLanguageInputs();
        state.languageLastResult = result;
        const next = byId("language-next");
        if (next) {
          next.hidden = false;
          next.textContent = result.completed ? languageTr("Finish lesson") : languageTr("Next phrase");
          next.dataset.nextStep = result.next_step === null || result.next_step === undefined
            ? ""
            : String(result.next_step);
          next.dataset.completed = result.completed ? "1" : "";
        }
      } else {
        setLanguageFeedback(parts.join(" "), "bad");
        setLanguageScout("wrong");
      }
    } catch (error) {
      setError("language-error", friendlyApiError(error, "The answer could not be checked."));
    }
  };

  const finishLanguageStep = async () => {
    const lesson = state.languageLesson;
    if (!lesson) return;
    const result = state.languageLastResult || {};
    if (result.completed) {
      const steps = languageStepList(lesson);
      setText("language-prompt", languageTr("Lesson complete."));
      setText("language-source", languageLessonTitle(lesson));
      setText("language-say", "");
      const optionsBox = byId("language-options");
      if (optionsBox) {
        clearNode(optionsBox);
        optionsBox.hidden = true;
      }
      const writeForm = byId("language-write-form");
      if (writeForm) writeForm.hidden = true;
      const speakBox = byId("language-speak-box");
      if (speakBox) speakBox.hidden = true;
      const audioBox = byId("language-audio-box");
      if (audioBox) audioBox.hidden = true;
      const meshNote = byId("language-mesh-note");
      if (meshNote) meshNote.hidden = true;
      setText("language-skill", languageTr("Lesson complete"));
      setText("language-progress-label", steps.length + " " + languageTr("of") + " " + steps.length);
      const fill = byId("language-progress");
      if (fill) fill.style.width = "100%";
      setLanguageFeedback(languageTr("Lesson complete. Progress saved locally."), "good");
      setLanguageScout("complete");
      const next = byId("language-next");
      if (next) next.hidden = true;
      state.languageLesson = null;
      state.languageAnswers = {};
      state.languageLastResult = null;
      await loadLanguage();
      if (typeof loadLearning === "function") {
        try { await loadLearning(); } catch (ignored) { /* the language result is already saved */ }
      }
      return;
    }
    const next = byId("language-next");
    const storedNext = next && next.dataset ? String(next.dataset.nextStep || "") : "";
    const target = storedNext !== "" ? Number(storedNext) : Number(state.languageStep || 0) + 1;
    state.languageStep = Number.isFinite(target) ? target : Number(state.languageStep || 0) + 1;
    state.languageLastResult = null;
    renderLanguageStep();
  };

  const playLanguageAudio = async () => {
    const lesson = state.languageLesson;
    if (!lesson) return;
    const steps = languageStepList(lesson);
    const step = steps[Number(state.languageStep || 0)] || {};
    const scenarioLesson = lesson.mode === "scenario";
    const text = String(scenarioLesson ? (step.answer || step.audio_text || "") : (step.audio_text || step.target_text || ""));
    if (!text) return;
    if (String(lesson.target_language || languageCourseCode()) !== "es") {
      setText(
        "language-audio-status",
        languageTr("A voice for this language is not available or verified. Use the pronunciation guide.")
      );
      return;
    }
    setText("language-audio-status", languageTr("Preparing local speech…"));
    if (typeof requestFieldSpeech !== "function") {
      setText("language-audio-status", languageTr("Local speech is not available. Use the pronunciation guide."));
      return;
    }
    try {
      const data = await requestFieldSpeech({ text }, true, (reason) => {
        if (reason === "ended") setText("language-audio-status", languageTr("Finished audio."));
      });
      if (
        data && data.ok && data.available &&
        (data.audio_base64 || (Array.isArray(data.segments) && data.segments.length))
      ) {
        setText(
          "language-audio-status",
          languageTr("Playing with local speech. A Spanish voice is not verified on phone hardware.")
        );
      } else {
        setText("language-audio-status", languageTr("Local speech is not available. Use the pronunciation guide."));
      }
    } catch (error) {
      setText("language-audio-status", languageTr("Local speech is not available. Use the pronunciation guide."));
    }
  };

  const resetLanguageLesson = () => {
    state.languageLesson = null;
    setLanguageScout("idle");
    state.languageLessonId = "";
    state.languageAnswers = {};
    state.languageLastResult = null;
    state.languageStep = 0;
    const panel = byId("language-lesson");
    if (panel) panel.hidden = true;
    setLanguageFeedback("", "");
    setError("language-error", "");
  };

  const bindLanguage = () => {
    const daily = byId("language-start-daily");
    if (daily) daily.addEventListener("click", () => startLanguageLesson("daily", ""));
    const review = byId("language-start-review");
    if (review) review.addEventListener("click", () => startLanguageLesson("review", ""));
    const refresh = byId("language-refresh");
    if (refresh) refresh.addEventListener("click", () => {
      loadLanguage().then(() => toast(languageTr("Language drills refreshed.")));
    });
    const select = byId("language-select");
    if (select) select.addEventListener("change", () => {
      const code = String(select.value || "");
      resetLanguageLesson();
      state.languageCode = code;
      loadLanguage(code);
    });
    const baseSelect = byId("language-base");
    if (baseSelect) baseSelect.addEventListener("change", () => {
      const base = String(baseSelect.value || "en");
      const target = languageCourseCode() || state.languageCode || "";
      resetLanguageLesson();
      state.languageBase = base;
      loadLanguage(target, base);
    });
    const life = byId("language-start-life");
    if (life) life.addEventListener("click", () => startLanguageLesson("life_first", ""));
    const form = byId("language-write-form");
    if (form) form.addEventListener("submit", (event) => {
      event.preventDefault();
      const input = byId("language-write-input");
      const value = input ? String(input.value || "").trim() : "";
      if (!value) {
        setError("language-error", languageTr("Write the phrase first."));
        return;
      }
      submitLanguageAnswer(value);
    });
    const next = byId("language-next");
    if (next) next.addEventListener("click", finishLanguageStep);
    const audio = byId("language-audio");
    if (audio) audio.addEventListener("click", playLanguageAudio);
    const audioStop = byId("language-audio-stop");
    if (audioStop) audioStop.addEventListener("click", () => {
      if (typeof fieldStopAudio === "function") fieldStopAudio();
      setText("language-audio-status", languageTr("Audio stopped."));
    });
    const reveal = byId("language-reveal");
    if (reveal) reveal.addEventListener("click", () => {
      const text = byId("language-reveal-text");
      if (text) text.hidden = false;
      setLanguageScout("curious");
    });
    const said = byId("language-said");
    if (said) said.addEventListener("click", () => submitLanguageAnswer("yes"));
    const tryAgain = byId("language-try-again");
    if (tryAgain) tryAgain.addEventListener("click", () => submitLanguageAnswer("no"));
  };
