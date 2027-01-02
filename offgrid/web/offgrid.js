/* OffGrid Studio: title, team badge, LAN peers, and guided home setup, independent of the chat bundle. */
(() => {
  const TITLE = "OffGrid Studio";

  const keepTitle = () => {
    if (document.title !== TITLE) document.title = TITLE;
  };
  const titleElement = document.querySelector("title");
  if (titleElement && window.MutationObserver) {
    new MutationObserver(keepTitle).observe(titleElement, { childList: true });
  }
  keepTitle();

  const badge = document.getElementById("offgrid-badge");
  const panel = document.getElementById("offgrid-team");
  const toggle = document.getElementById("offgrid-team-toggle");
  const status = document.getElementById("offgrid-status");
  const summary = document.getElementById("offgrid-summary");
  const logout = document.getElementById("offgrid-logout");
  const peersPanel = document.getElementById("offgrid-peers");
  const peersState = document.getElementById("offgrid-peers-state");
  const peersList = document.getElementById("offgrid-peers-list");
  if (!badge || !panel || !toggle) return;

  const homePanel = document.getElementById("offgrid-home");
  const homeToggle = document.getElementById("offgrid-home-toggle");
  const homeStatus = document.getElementById("offgrid-home-status");
  const homeConnected = document.getElementById("offgrid-home-connected");
  const homeConnectedSummary = document.getElementById("offgrid-home-connected-summary");
  const homeAdd = document.getElementById("offgrid-home-add");
  const homeForm = document.getElementById("offgrid-home-form");
  const homeUrl = document.getElementById("offgrid-home-url");
  const homeToken = document.getElementById("offgrid-home-token");
  const homeScan = document.getElementById("offgrid-home-scan");
  const homeError = document.getElementById("offgrid-home-error");
  const homeDevices = document.getElementById("offgrid-home-devices");
  const homeFound = document.getElementById("offgrid-home-found");
  const homeEntities = document.getElementById("offgrid-home-entities");
  const homeName = document.getElementById("offgrid-home-name");
  const homeControl = document.getElementById("offgrid-home-control");
  const homeSave = document.getElementById("offgrid-home-save");
  const homeBack = document.getElementById("offgrid-home-back");
  const homePreview = document.getElementById("offgrid-home-preview");
  const homePreviewSummary = document.getElementById("offgrid-home-preview-summary");
  const homePreviewList = document.getElementById("offgrid-home-preview-list");
  const homePreviewNote = document.getElementById("offgrid-home-preview-note");
  const homeConfirm = document.getElementById("offgrid-home-confirm");
  const homeCancel = document.getElementById("offgrid-home-cancel");
  const homeUndo = document.getElementById("offgrid-home-undo");
  const homeSuccess = document.getElementById("offgrid-home-success");
  const homeRecipeList = document.getElementById("offgrid-home-recipe-list");
  const homeRecipeStatus = document.getElementById("offgrid-home-recipe-status");
  const homePackList = document.getElementById("offgrid-home-pack-list");
  const homePackDetail = document.getElementById("offgrid-home-pack-detail");
  const homePackStatus = document.getElementById("offgrid-home-pack-status");
  const panicStatus = document.getElementById("offgrid-panic-status");
  const panicMessage = document.getElementById("offgrid-panic-message");
  const panicTrigger = document.getElementById("offgrid-panic-trigger");
  const panicLongPress = document.getElementById("offgrid-panic-long-press");
  const panicTest = document.getElementById("offgrid-panic-test");
  const panicStopTest = document.getElementById("offgrid-panic-stop-test");
  const panicRefresh = document.getElementById("offgrid-panic-refresh");
  const panicCancelForm = document.getElementById("offgrid-panic-cancel-form");
  const panicCancelPassphrase = document.getElementById("offgrid-panic-cancel-passphrase");
  const panicImOk = document.getElementById("offgrid-panic-im-ok");
  const panicSpeechForm = document.getElementById("offgrid-panic-speech-form");
  const panicSpeechText = document.getElementById("offgrid-panic-speech-text");
  const panicSpeechNote = document.getElementById("offgrid-panic-speech-note");
  const panicWho = document.getElementById("offgrid-panic-who");
  const panicVolunteers = document.getElementById("offgrid-panic-volunteers");
  const panicEmergency = document.getElementById("offgrid-panic-emergency");
  const panicProfile = document.getElementById("offgrid-panic-profile");
  const panicProfileUse = document.getElementById("offgrid-panic-profile-use");
  const panicProfileName = document.getElementById("offgrid-panic-profile-name");
  const panicActionList = document.getElementById("offgrid-panic-action-list");
  const panicBuilderDevice = document.getElementById("offgrid-panic-builder-device");
  const panicBuilderPoint = document.getElementById("offgrid-panic-builder-point");
  const panicBuilderValue = document.getElementById("offgrid-panic-builder-value");
  const panicBuilderTarget = document.getElementById("offgrid-panic-builder-target");
  const panicBuilderContact = document.getElementById("offgrid-panic-builder-contact");
  const panicSaveProfile = document.getElementById("offgrid-panic-save-profile");
  const panicWizard = document.getElementById("offgrid-panic-wizard");
  const panicWizardNote = document.getElementById("offgrid-panic-wizard-note");
  const panicCompleteWizard = document.getElementById("offgrid-panic-complete-wizard");
  const panicSetPanic = document.getElementById("offgrid-panic-panic-phrase");
  const panicSetDuress = document.getElementById("offgrid-panic-duress-phrase");
  const panicSetCancel = document.getElementById("offgrid-panic-set-cancel");
  const panicSetDuressCancel = document.getElementById("offgrid-panic-set-duress-cancel");
  const panicSaveSetup = document.getElementById("offgrid-panic-save-setup");
  const panicContactName = document.getElementById("offgrid-panic-contact-name");
  const panicContactChannel = document.getElementById("offgrid-panic-contact-channel");
  const panicAddContact = document.getElementById("offgrid-panic-add-contact");
  const panicContacts = document.getElementById("offgrid-panic-contacts");
  const panicButtonKind = document.getElementById("offgrid-panic-button-kind");
  const panicButtonLabel = document.getElementById("offgrid-panic-button-label");
  const panicButtonGesture = document.getElementById("offgrid-panic-button-gesture");
  const panicPairButton = document.getElementById("offgrid-panic-pair-button");
  const panicButtonSteps = document.getElementById("offgrid-panic-button-steps");
  const panicButtons = document.getElementById("offgrid-panic-buttons");
  const panicButtonLong = document.getElementById("offgrid-panic-button-long");
  const panicFalseForm = document.getElementById("offgrid-panic-false-form");
  const panicFalseReason = document.getElementById("offgrid-panic-false-reason");
  const panicFalseList = document.getElementById("offgrid-panic-false-list");
  const panicAudit = document.getElementById("offgrid-panic-audit");

  const phonePanel = document.getElementById("offgrid-phone");
  const phoneToggle = document.getElementById("offgrid-phone-toggle");
  const phoneStatus = document.getElementById("offgrid-phone-status");
  const phonePairing = document.getElementById("offgrid-phone-pairing");
  const phoneQr = document.getElementById("offgrid-phone-qr");
  const phoneUrl = document.getElementById("offgrid-phone-url");
  const phoneExpiry = document.getElementById("offgrid-phone-expiry");
  const phoneError = document.getElementById("offgrid-phone-error");
  const phoneStart = document.getElementById("offgrid-phone-start");
  const phoneStop = document.getElementById("offgrid-phone-stop");

  const mechanicPanel = document.getElementById("offgrid-mechanic");
  const mechanicToggle = document.getElementById("offgrid-mechanic-toggle");
  const mechanicStatus = document.getElementById("offgrid-mechanic-status");
  const mechanicList = document.getElementById("offgrid-mechanic-list");
  const mechanicTarget = document.getElementById("offgrid-mechanic-target");
  const mechanicSymptom = document.getElementById("offgrid-mechanic-symptom");
  const mechanicDiagnose = document.getElementById("offgrid-mechanic-diagnose");
  const mechanicPlan = document.getElementById("offgrid-mechanic-plan");
  const mechanicForm = document.getElementById("offgrid-mechanic-form");
  const mechanicName = document.getElementById("offgrid-mechanic-name");
  const mechanicKind = document.getElementById("offgrid-mechanic-kind");
  const mechanicYear = document.getElementById("offgrid-mechanic-year");
  const mechanicMake = document.getElementById("offgrid-mechanic-make");
  const mechanicModel = document.getElementById("offgrid-mechanic-model");
  const mechanicVin = document.getElementById("offgrid-mechanic-vin");
  const mechanicRecall = document.getElementById("offgrid-mechanic-recall");
  const mechanicRecallConsent = document.getElementById(
    "offgrid-mechanic-recall-consent"
  );
  const mechanicRecallConsentText = document.getElementById(
    "offgrid-mechanic-recall-consent-text"
  );
  const mechanicRecallAgree = document.getElementById("offgrid-mechanic-recall-agree");
  const mechanicRecallSend = document.getElementById("offgrid-mechanic-recall-send");
  const mechanicRecallCancel = document.getElementById("offgrid-mechanic-recall-cancel");
  const mechanicRecallResult = document.getElementById(
    "offgrid-mechanic-recall-result"
  );
  let mechanicOnlineAllowed = true;
  const mechanicSerial = document.getElementById("offgrid-mechanic-serial");
  const mechanicManual = document.getElementById("offgrid-mechanic-manual");
  const mechanicNotes = document.getElementById("offgrid-mechanic-notes");
  const mechanicAdd = document.getElementById("offgrid-mechanic-add");
  const mechanicTrain = document.getElementById("offgrid-mechanic-train");
  const mechanicTrainStatus = document.getElementById("offgrid-mechanic-train-status");
  const mechanicError = document.getElementById("offgrid-mechanic-error");

  const guidesPanel = document.getElementById("offgrid-guides");
  const guidesToggle = document.getElementById("offgrid-guides-toggle");
  const guidesStatus = document.getElementById("offgrid-guides-status");
  const guidesSaved = document.getElementById("offgrid-guides-saved");
  const guidesForm = document.getElementById("offgrid-guides-form");
  const guidesFile = document.getElementById("offgrid-guides-file");
  const guidesName = document.getElementById("offgrid-guides-name");
  const guidesForce = document.getElementById("offgrid-guides-force");
  const guidesBuild = document.getElementById("offgrid-guides-build");
  const guidesError = document.getElementById("offgrid-guides-error");
  const guidesResult = document.getElementById("offgrid-guides-result");

  const trainingPanel = document.getElementById("offgrid-training");
  const trainingToggle = document.getElementById("offgrid-training-toggle");
  const trainingStatus = document.getElementById("offgrid-training-status");
  const trainingForm = document.getElementById("offgrid-training-form");
  const trainingPaths = document.getElementById("offgrid-training-paths");
  const trainingHardware = document.getElementById("offgrid-training-hardware");
  const trainingTests = document.getElementById("offgrid-training-tests");
  const trainingCommand = document.getElementById("offgrid-training-command");
  const trainingModel = document.getElementById("offgrid-training-model");
  const trainingAccept = document.getElementById("offgrid-training-accept");
  const trainingInterval = document.getElementById("offgrid-training-interval");
  const trainingMaxFiles = document.getElementById("offgrid-training-max-files");
  const trainingKeep = document.getElementById("offgrid-training-keep");
  const trainingTimeout = document.getElementById("offgrid-training-timeout");
  const trainingSave = document.getElementById("offgrid-training-save");
  const trainingRun = document.getElementById("offgrid-training-run");
  const trainingError = document.getElementById("offgrid-training-error");
  const trainingNote = document.getElementById("offgrid-training-note");
  const trainingLast = document.getElementById("offgrid-training-last");
  const trainingTrends = document.getElementById("offgrid-training-trends");
  const trainingLessons = document.getElementById("offgrid-training-lessons");

  const modelsPanel = document.getElementById("offgrid-models");
  const modelsToggle = document.getElementById("offgrid-models-toggle");
  const modelsStatus = document.getElementById("offgrid-models-status");
  const modelsList = document.getElementById("offgrid-models-list");
  const modelForm = document.getElementById("offgrid-model-form");
  const modelName = document.getElementById("offgrid-model-name");
  const modelEndpoint = document.getElementById("offgrid-model-endpoint");
  const modelId = document.getElementById("offgrid-model-id");
  const modelAdd = document.getElementById("offgrid-model-add");
  const modelsError = document.getElementById("offgrid-models-error");
  const modelsNote = document.getElementById("offgrid-models-note");
  const modelsReload = document.getElementById("offgrid-models-reload");

  let loadingState = null;
  let lastPanelMarkup = "";
  let homeState = null;
  let trainingState = null;
  let pendingHome = null;
  let phoneExpiryTimer = null;
  let homePacks = [];
  let activePackId = "";

  const setLoading = (loading) => {
    if (loadingState === loading) return;
    loadingState = loading;
    badge.setAttribute("aria-busy", String(loading));
    if (!summary) return;
    summary.classList.toggle("offgrid-skeleton", loading);
    if (loading) summary.setAttribute("aria-hidden", "true");
    else summary.removeAttribute("aria-hidden");
  };

  const setText = (element, value) => {
    if (element && element.textContent !== value) element.textContent = value;
  };

  const setModelsError = (message) => {
    if (!modelsError) return;
    setText(modelsError, message || "");
    if (message) modelsError.removeAttribute("hidden");
    else modelsError.setAttribute("hidden", "");
  };

  const setModelsNote = (message) => {
    if (!modelsNote) return;
    setText(modelsNote, message || "");
    if (message) modelsNote.removeAttribute("hidden");
    else modelsNote.setAttribute("hidden", "");
  };

  const setTrainingError = (message) => {
    if (!trainingError) return;
    setText(trainingError, message || "");
    if (message) trainingError.removeAttribute("hidden");
    else trainingError.setAttribute("hidden", "");
  };

  const setTrainingNote = (message) => {
    if (!trainingNote) return;
    setText(trainingNote, message || "");
    if (message) trainingNote.removeAttribute("hidden");
    else trainingNote.setAttribute("hidden", "");
  };

  const renderModels = (models) => {
    if (!modelsList) return;
    const entries = Array.isArray(models) ? models : [];
    modelsList.innerHTML = entries.length
      ? entries.map((entry) =>
          '<article class="offgrid-model"><div><strong>' +
          escape(entry.name) +
          '</strong><span>' +
          escape(entry.model || "automatic") +
          " @ " +
          escape(entry.endpoint) +
          '</span></div><button type="button" class="offgrid-model-remove" data-model-remove="' +
          escape(entry.name) +
          '">Remove</button></article>'
        ).join("")
      : '<p class="offgrid-model-empty">No named models yet.</p>';
  };

  const trainingTime = (value) => {
    const stamp = Number(value);
    if (!Number.isFinite(stamp) || stamp <= 0) return "never";
    const date = new Date(stamp * 1000);
    return Number.isNaN(date.getTime()) ? "never" : date.toLocaleString();
  };

  const trainingMetric = (value) => {
    if (value === null || value === undefined || value === "") return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  };

  const trainingDuration = (value) => {
    const number = trainingMetric(value);
    return number === null ? "" : number.toFixed(2) + "s";
  };

  const trainingDelta = (value, unit) => {
    const number = trainingMetric(value);
    if (number === null || number === 0) return "";
    const shown = Number.isInteger(number) ? String(number) : number.toFixed(2);
    return (number > 0 ? "+" : "") + shown + unit;
  };

  const hasTrainingComparison = (value) =>
    Boolean(value) && typeof value === "object" &&
    Object.keys(value).length > 0;

  const renderTrainingComparison = (comparison, title = "Since last run") => {
    if (!hasTrainingComparison(comparison)) return "";
    if (!comparison.available) {
      return '<div class="offgrid-training-comparison">' +
        '<p class="offgrid-training-empty">No previous training run to compare.</p>' +
        "</div>";
    }
    const failures = comparison.failures || {};
    const previousFailed = trainingMetric(failures.previous);
    const currentFailed = trainingMetric(failures.current);
    const failureLine = previousFailed !== null && currentFailed !== null
      ? "Required failures " + previousFailed + " \u2192 " + currentFailed +
        " (" + (trainingMetric(failures.new) || 0) + " new, " +
        (trainingMetric(failures.fixed) || 0) + " fixed)"
      : "";
    const warnings = comparison.warnings || {};
    const previousWarnings = trainingMetric(warnings.previous);
    const currentWarnings = trainingMetric(warnings.current);
    const warningLine = previousWarnings !== null && currentWarnings !== null &&
      (previousWarnings > 0 || currentWarnings > 0 ||
        (trainingMetric(warnings.new) || 0) > 0 ||
        (trainingMetric(warnings.fixed) || 0) > 0)
      ? "Optional warnings " + previousWarnings + " \u2192 " + currentWarnings +
        " (" + (trainingMetric(warnings.new) || 0) + " new, " +
        (trainingMetric(warnings.fixed) || 0) + " fixed)"
      : "";
    const testFailures = comparison.test_failures || {};
    const previousTests = trainingMetric(testFailures.previous);
    const currentTests = trainingMetric(testFailures.current);
    const testFailureLine = previousTests !== null && currentTests !== null
      ? "Test failures " + previousTests + " \u2192 " + currentTests +
        " (" + (trainingMetric(testFailures.new) || 0) + " new, " +
        (trainingMetric(testFailures.fixed) || 0) + " fixed)"
      : "";
    const duration = comparison.test_duration || {};
    const previousDuration = trainingDuration(duration.previous);
    const currentDuration = trainingDuration(duration.current);
    const previousRan = duration.previous_ran === true;
    const currentRan = duration.current_ran === true;
    const durationLine = previousDuration && currentDuration
      ? "Test time " + previousDuration + " \u2192 " + currentDuration +
        " (" + (trainingDelta(duration.delta, "s") || "no change") + ")"
      : currentDuration
        ? "Test time " + currentDuration + " (previous " +
          (previousRan ? "run did not report a duration" : "run did not run tests") + ")"
        : previousDuration
          ? "Test time " + previousDuration + " previous; " +
            (currentRan ? "current run did not report a duration" : "no test ran this time")
          : "";
    const files = comparison.files || {};
    const lessons = comparison.lessons || {};
    const syntax = comparison.syntax_errors || {};
    const counts = [];
    if (trainingMetric(files.previous) !== null && trainingMetric(files.current) !== null) {
      counts.push("Files " + files.previous + " \u2192 " + files.current +
        " (" + (trainingDelta(files.delta, "") || "no change") + ")");
    }
    if (trainingMetric(lessons.previous) !== null && trainingMetric(lessons.current) !== null) {
      counts.push("Lessons " + lessons.previous + " \u2192 " + lessons.current +
        " (" + (trainingDelta(lessons.delta, "") || "no change") + ")");
    }
    if (trainingMetric(syntax.previous) !== null && trainingMetric(syntax.current) !== null) {
      counts.push("Syntax " + syntax.previous + " \u2192 " + syntax.current +
        " (" + (trainingDelta(syntax.delta, "") || "no change") + ")");
    }
    const failureRows = [];
    const appendFailures = (items, label, tone) => {
      (Array.isArray(items) ? items : []).slice(0, 5).forEach((item) => {
        if (!item || typeof item !== "object") return;
        const name = [item.category, item.name].filter(Boolean).join(" \xB7 ");
        failureRows.push('<div class="offgrid-training-change ' + tone + '">' +
          "<strong>" + escape(label) + "</strong><span>" +
          escape(name) + "</span>" +
          (item.detail ? "<em>" + escape(item.detail) + "</em>" : "") +
          "</div>");
      });
      const extra = (Array.isArray(items) ? items : []).length - 5;
      if (extra > 0) {
        failureRows.push('<p class="offgrid-training-meta">' + escape(label) +
          " " + extra + " more</p>");
      }
    };
    appendFailures(comparison.new_failures, "New failure", "offgrid-training-change-new");
    appendFailures(comparison.fixed_failures, "Fixed failure", "offgrid-training-change-fixed");
    appendFailures(comparison.new_warnings, "New warning", "offgrid-training-change-warning");
    appendFailures(comparison.fixed_warnings, "Fixed warning", "offgrid-training-change-fixed");
    const appendTestFailures = (items, label, tone) => {
      (Array.isArray(items) ? items : []).slice(0, 5).forEach((item) => {
        if (!item || typeof item !== "object") return;
        const identity = (item.path || "?") +
          (item.case ? "::" + item.case : "");
        failureRows.push('<div class="offgrid-training-change ' + tone + '">' +
          "<strong>" + escape(label) + "</strong><span>" +
          escape(identity) + "</span>" +
          (item.message ? "<em>" + escape(item.message) + "</em>" : "") +
          "</div>");
      });
      const extra = (Array.isArray(items) ? items : []).length - 5;
      if (extra > 0) {
        failureRows.push('<p class="offgrid-training-meta">' + escape(label) +
          " " + extra + " more</p>");
      }
    };
    appendTestFailures(
      comparison.new_test_failures, "New test", "offgrid-training-change-new"
    );
    appendTestFailures(
      comparison.fixed_test_failures, "Fixed test", "offgrid-training-change-fixed"
    );
    (Array.isArray(syntax.new) ? syntax.new : []).slice(0, 5).forEach((item) => {
      if (!item || typeof item !== "object") return;
      failureRows.push('<div class="offgrid-training-change offgrid-training-change-new">' +
        "<strong>New syntax</strong><span>" + escape(item.path || "?") + ":" +
        escape(item.line || 0) + "</span><em>" + escape(item.message || "") +
        "</em></div>");
    });
    (Array.isArray(syntax.fixed) ? syntax.fixed : []).slice(0, 5).forEach((item) => {
      if (!item || typeof item !== "object") return;
      failureRows.push('<div class="offgrid-training-change offgrid-training-change-fixed">' +
        "<strong>Fixed syntax</strong><span>" + escape(item.path || "?") + ":" +
        escape(item.line || 0) + "</span><em>" + escape(item.message || "") +
        "</em></div>");
    });
    const alertRows = [];
    (Array.isArray(comparison.alerts) ? comparison.alerts : []).forEach((item) => {
      if (!item || typeof item !== "object") return;
      alertRows.push('<div class="offgrid-training-change offgrid-training-change-warning">' +
        "<strong>Local alert \xB7 " + escape(item.title || "training regression") +
        "</strong><span>" + escape(item.detail || "") + "</span></div>");
    });
    return '<div class="offgrid-training-comparison">' +
      '<div class="offgrid-training-section-head"><strong>' + escape(title) +
      '</strong><span>' + escape(comparison.previous_id || "previous run") +
      "</span></div>" +
      (failureLine ? '<p class="offgrid-training-meta">' + escape(failureLine) + "</p>" : "") +
      (warningLine ? '<p class="offgrid-training-meta">' + escape(warningLine) + "</p>" : "") +
      (testFailureLine && (previousRan || currentRan)
        ? '<p class="offgrid-training-meta">' + escape(testFailureLine) + "</p>"
        : "") +
      (durationLine ? '<p class="offgrid-training-meta">' + escape(durationLine) + "</p>" : "") +
      (counts.length ? '<p class="offgrid-training-meta">' + escape(counts.join(" \xB7 ")) + "</p>" : "") +
      alertRows.join("") + failureRows.join("") + "</div>";
  };

  const renderTrainingLast = (last, comparison, baseline) => {
    if (!trainingLast) return;
    if (!last) {
      trainingLast.innerHTML =
        '<p class="offgrid-training-empty">No training cycle has run yet.</p>';
      return;
    }
    const checks = Array.isArray(last.checks) ? last.checks : [];
    const failed = checks.filter((check) => check && check.ok === false);
    const required = failed.filter((check) => check.required !== false);
    const software = last.software || {};
    const tests = software.tests || null;
    const testLine = tests && tests.ran
      ? (tests.ok
        ? "tests passed"
        : "tests failed (exit " + escape(tests.exit_code) + ")")
      : tests && tests.reason
        ? "tests not run: " + escape(tests.reason)
        : "tests not run";
    const rows = failed.length
      ? failed.map((check) => {
          const warning = check.required === false;
          return '<div class="offgrid-training-failure' +
            (warning ? " offgrid-training-warning" : "") + '">' +
            '<strong>' + escape(check.category || "check") + " · " +
            escape(check.name || "") + "</strong>" +
            '<span>' + escape(check.detail || "") + "</span>" +
            (check.fix ? "<em>Fix: " + escape(check.fix) + "</em>" : "") +
            "</div>";
        }).join("")
      : '<p class="offgrid-training-ok">No failed checks.</p>';
    const lessons = Array.isArray(last.lessons) ? last.lessons.length : 0;
    trainingLast.innerHTML =
      '<div class="offgrid-training-section-head"><strong>Last run</strong><span>' +
      escape(last.id || "") + " · " + escape(trainingTime(last.timestamp)) +
      "</span></div>" +
      '<p class="offgrid-training-meta">' +
      escape(String(software.files || 0)) + " file(s) · " + lessons +
      " lesson(s) · " + testLine + "</p>" +
      '<p class="offgrid-training-health ' +
      (required.length ? "offgrid-training-unhealthy" : "offgrid-training-healthy") +
      '">' +
      (required.length
        ? required.length + " required failure(s)"
        : "All required checks passed") + "</p>" +
      renderTrainingComparison(comparison) +
      renderTrainingComparison(baseline, "Since last healthy run") +
      '<div class="offgrid-training-failures">' + rows + "</div>";
  };

  const renderTrainingTrends = (history) => {
    if (!trainingTrends) return;
    const items = (Array.isArray(history) ? history : []).slice(0, 10).reverse();
    if (!items.length) {
      trainingTrends.innerHTML =
        '<p class="offgrid-training-empty">No history yet.</p>';
      return;
    }
    const maxFiles = Math.max(
      1,
      ...items.map((row) => Number(row.software_files) || 0)
    );
    const rows = items.map((row) => {
      const files = Number(row.software_files) || 0;
      const lessons = Number(row.lessons) || 0;
      const healthy = Boolean(row.healthy);
      const test = row.test_ok === true
        ? "tests ok"
        : row.test_ok === false
          ? "tests failed"
          : "no test";
      return '<div class="offgrid-training-trend">' +
        '<span class="offgrid-training-trend-state ' +
        (healthy
          ? "offgrid-training-trend-ok"
          : "offgrid-training-trend-failed") + '">' +
        (healthy ? "ok" : "failed") + "</span>" +
        '<progress class="offgrid-training-bar" value="' + files +
        '" max="' + maxFiles + '"></progress>' +
        '<span class="offgrid-training-trend-meta">' + files + " files · " +
        lessons + " lessons · " + test + "</span></div>";
    }).join("");
    trainingTrends.innerHTML =
      '<div class="offgrid-training-section-head"><strong>History trends</strong><span>' +
      items.length + " recent run(s), oldest to newest</span></div>" + rows;
  };

  const renderTrainingLessons = (pending) => {
    if (!trainingLessons) return;
    const items = Array.isArray(pending) ? pending : [];
    if (!items.length) {
      trainingLessons.innerHTML =
        '<p class="offgrid-training-empty">No pending training lessons.</p>';
      return;
    }
    const rows = items.map((item) => {
      const source = item.url
        ? '<a href="' + escape(item.url) + '" target="_blank" rel="noreferrer"' +
          (item.title ? ' title="' + escape(item.title) + '"' : "") + ">" +
          escape(item.source || "source") + "</a>"
        : escape(item.source || "");
      return '<article class="offgrid-training-lesson">' +
        '<div class="offgrid-training-lesson-meta"><span>' +
        escape(item.kind || "lesson") + "</span><span>" +
        source + "</span></div>" +
        "<p>" + escape(item.text || "") + "</p>" +
        '<div class="offgrid-training-lesson-actions">' +
        '<button type="button" data-training-lesson="' + escape(item.id) +
        '" data-training-action="accept">Accept</button>' +
        '<button type="button" class="offgrid-secondary" data-training-lesson="' +
        escape(item.id) + '" data-training-action="reject">Reject</button>' +
        "</div></article>";
    }).join("");
    trainingLessons.innerHTML =
      '<div class="offgrid-training-section-head"><strong>Pending lessons</strong><span>' +
      items.length + " waiting for review</span></div>" + rows;
  };

  const fillTrainingForm = (config) => {
    if (!config) return;
    const paths = Array.isArray(config.software_paths)
      ? config.software_paths
      : ["."];
    if (trainingPaths) trainingPaths.value = paths.join(", ");
    if (trainingHardware) trainingHardware.checked = config.hardware !== false;
    if (trainingTests) trainingTests.checked = Boolean(config.run_tests);
    if (trainingCommand) trainingCommand.value = config.test_command || "";
    if (trainingModel) trainingModel.checked = config.model_summary !== false;
    if (trainingAccept) {
      trainingAccept.checked = Boolean(config.accept_diagnostics);
    }
    if (trainingInterval) {
      trainingInterval.value = String(config.interval || 3600);
    }
    if (trainingMaxFiles) {
      trainingMaxFiles.value = String(config.max_files || 4000);
    }
    if (trainingKeep) {
      trainingKeep.value = String(config.keep_reports || 50);
    }
    if (trainingTimeout) {
      trainingTimeout.value = String(config.test_timeout || 300);
    }
  };

  const renderTraining = (data) => {
    const payload = data || {};
    trainingState = payload;
    if (trainingStatus) {
      const last = payload.last;
      setText(
        trainingStatus,
        last ? (last.healthy ? "healthy" : "attention needed") : "not run yet"
      );
      trainingStatus.className = "offgrid-training-status" +
        (last && !last.healthy ? " offgrid-training-attention" : "");
    }
    const warnings = Array.isArray(payload.config_warnings)
      ? payload.config_warnings
      : [];
    const pending = Array.isArray(payload.pending) ? payload.pending : [];
    setTrainingError(warnings.join(" "));
    let setupNote = payload.config_notice || "";
    if (setupNote && pending.length) {
      setupNote += " Pending lessons can still be reviewed here.";
    } else if (setupNote) {
      setupNote += " Save the form above to run it.";
    }
    setTrainingNote(
      [payload.message || "", setupNote].filter(Boolean).join(" ")
    );
    renderTrainingLast(
      payload.last,
      payload.comparison || (payload.last && payload.last.comparison),
      payload.healthy_baseline || (payload.last && payload.last.healthy_baseline)
    );
    renderTrainingTrends(payload.history);
    renderTrainingLessons(payload.pending);
  };

  const setPanel = (markup) => {
    if (lastPanelMarkup === markup) return;
    lastPanelMarkup = markup;
    panel.innerHTML = markup;
  };

  const setStatus = (text, className) => {
    if (!status) return;
    if (status.textContent !== text) status.textContent = text;
    if (status.className !== className) status.className = className;
  };

  const escape = (value) =>
    String(value == null ? "" : value).replace(/[&<>"']/g, (character) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[character]));

  const setHomeError = (message) => {
    if (!homeError) return;
    setText(homeError, message || "");
    if (message) homeError.removeAttribute("hidden");
    else homeError.setAttribute("hidden", "");
  };

  const setHomeSuccess = (message) => {
    if (!homeSuccess) return;
    setText(homeSuccess, message || "");
    if (message) homeSuccess.removeAttribute("hidden");
    else homeSuccess.setAttribute("hidden", "");
  };

  const setRecipeStatus = (message, isError) => {
    if (!homeRecipeStatus) return;
    setText(homeRecipeStatus, message || "");
    homeRecipeStatus.className = "offgrid-home-recipe-status" +
      (isError ? " offgrid-home-recipe-error" : "");
    if (message) homeRecipeStatus.removeAttribute("hidden");
    else homeRecipeStatus.setAttribute("hidden", "");
  };

  const recipeAutomation = (recipe) => {
    const raw = String(recipe.automation_state || "").toLowerCase();
    const state = ["active", "missing", "unverified"].includes(raw)
      ? raw
      : "unverified";
    const label = state.charAt(0).toUpperCase() + state.slice(1);
    const stamp = Number(recipe.last_checked);
    const checked = Number.isFinite(stamp) && stamp > 0
      ? new Date(stamp * 1000)
      : null;
    const checkedTime = checked && !Number.isNaN(checked.getTime())
      ? checked.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
      : "";
    return {
      state,
      label,
      checked: checkedTime ? "last checked " + checkedTime : "not checked yet",
      checkedTitle: checked && !Number.isNaN(checked.getTime())
        ? checked.toLocaleString()
        : "No completed automation check yet",
    };
  };

  const renderHomeRecipes = (recipes) => {
    if (!homeRecipeList) return;
    const items = Array.isArray(recipes) ? recipes : [];
    if (!items.length) {
      homeRecipeList.innerHTML =
        '<p class="offgrid-home-recipe-empty">Recipes are unavailable right now.</p>';
      return;
    }
    homeRecipeList.innerHTML = items.map((recipe) => {
      const title = recipe.title || "Recipe";
      const available = Boolean(recipe.available);
      const enabled = Boolean(recipe.enabled);
      const automation = recipeAutomation(recipe);
      const reason = recipe.reason || "";
      const preview = recipe.preview || "";
      const action = recipe.action || "";
      const home = recipe.home || "";
      const entity = recipe.entity || recipe.entity_id || "";
      const entityName = recipe.entity_name || "";
      const candidates = Array.isArray(recipe.candidates)
        ? recipe.candidates.filter((candidate) =>
          candidate && candidate.home && (candidate.entity || candidate.entity_id)
        )
        : [];
      const multiple = Boolean(recipe.selection_required) || candidates.length > 1;
      const showSelection = multiple && !enabled;
      const canEnable = available && !enabled;
      const needsChoice = multiple && (!home || !entity);
      const buttonLabel = enabled
        ? (automation.state === "active"
          ? (home ? "Enabled in " + home : "Enabled")
          : "Enabled locally")
        : !available
          ? "Enable"
          : needsChoice
            ? "Choose home and entity"
            : "Enable in " + home;
      const buttonDisabled = !canEnable || needsChoice;
      const button = '<button type="button" data-recipe-enable="' +
        escape(recipe.id) + '" data-recipe-home="' + escape(home) +
        '" data-recipe-entity="' + escape(entity) + '"' +
        (buttonDisabled ? " disabled" : "") + ">" + escape(buttonLabel) + "</button>";
      const removeButton = enabled && automation.state === "active"
        ? '<button type="button" class="offgrid-recipe-remove" data-recipe-remove="' +
          escape(recipe.id) + '" data-recipe-home="' + escape(home) +
          '" data-recipe-entity="' + escape(entity) + '">Remove</button>'
        : "";

      let target = "";
      let entityLine = "";
      if (showSelection) {
        const homes = [];
        candidates.forEach((candidate) => {
          if (homes.indexOf(candidate.home) === -1) homes.push(candidate.home);
        });
        homes.sort();
        const homeOptions = '<option value="">Choose home</option>' +
          homes.map((value) =>
            '<option value="' + escape(value) + '"' +
            (value === home ? " selected" : "") + ">" + escape(value) + "</option>"
          ).join("");
        const entityOptions = '<option value="">Choose entity</option>' +
          candidates.map((candidate) => {
            const candidateHome = candidate.home;
            const candidateEntity = candidate.entity || candidate.entity_id;
            const candidateName = candidate.entity_name || candidateEntity;
            const selected = candidateHome === home && candidateEntity === entity;
            const unavailable = candidateHome !== home;
            return '<option value="' + escape(candidateEntity) +
              '" data-home="' + escape(candidateHome) +
              '" data-preview="' + escape(candidate.preview || "") + '"' +
              (selected ? " selected" : "") +
              (unavailable ? " disabled hidden" : "") + ">" +
              escape(candidateName + " — " + candidateEntity) + "</option>";
          }).join("");
        target = '<div class="offgrid-recipe-selection">' +
          '<label>Target home<select data-recipe-home-select>' + homeOptions +
          "</select></label>" +
          '<label>Entity<select data-recipe-entity-select>' + entityOptions +
          "</select></label></div>";
        entityLine = '<p class="offgrid-recipe-entity">Entity ID: <code data-recipe-entity-id>' +
          escape(entity || "Choose an entity") + "</code></p>";
      } else {
        target = '<p class="offgrid-recipe-target">Target home: <strong>' +
          escape(home || "not selected") + "</strong>" +
          (entityName ? " · Entity: <strong>" + escape(entityName) + "</strong>" : "") +
          "</p>";
        if (entity) {
          entityLine = '<p class="offgrid-recipe-entity">Entity ID: <code>' +
            escape(entity) + "</code></p>";
        }
      }

      let note;
      if (enabled) {
        note = automation.state === "active"
          ? "Active in Home Assistant"
          : "Enabled locally; verification pending";
      } else if (automation.state === "missing") {
        note = available ? "Not in Home Assistant" : reason;
      } else if (automation.state === "active") {
        note = "Found in Home Assistant";
      } else if (!available) {
        note = reason;
      } else if (automation.state === "unverified") {
        note = "Could not verify with Home Assistant";
      } else {
        note = needsChoice ? "Choose a home and entity" : "Ready to enable";
      }
      return '<article class="offgrid-recipe" data-recipe="' + escape(recipe.id || "") +
        '" data-choose-preview="' + escape(preview) + '">' +
        '<div class="offgrid-recipe-title"><strong>' + escape(title) + "</strong>" +
        (action ? '<span>' + escape(action) + "</span>" : "") + "</div>" +
        '<p class="offgrid-recipe-automation">' +
        '<span class="offgrid-recipe-state offgrid-recipe-state-' + automation.state + '">' +
        escape(automation.label) + "</span>" +
        '<span class="offgrid-recipe-checked" title="' + escape(automation.checkedTitle) + '">' +
        escape(automation.checked) + "</span></p>" +
        target + entityLine +
        (preview
          ? '<div class="offgrid-recipe-preview"><span>Preview</span><p data-recipe-preview>' +
            escape(preview) + "</p></div>"
          : "") +
        '<div class="offgrid-recipe-foot">' + button + removeButton +
        '<span class="offgrid-recipe-note">' + escape(note) + "</span></div>" +
        "</article>";
    }).join("");
    homeRecipeList.querySelectorAll("[data-recipe-home-select]").forEach((select) => {
      updateRecipeSelection(select.closest(".offgrid-recipe"));
    });
  };

  const updateRecipeSelection = (card) => {
    if (!card) return;
    const homeSelect = card.querySelector("[data-recipe-home-select]");
    const entitySelect = card.querySelector("[data-recipe-entity-select]");
    const button = card.querySelector("button[data-recipe-enable]");
    const entityId = card.querySelector("[data-recipe-entity-id]");
    const preview = card.querySelector("[data-recipe-preview]");
    if (!homeSelect || !entitySelect) return;
    const home = homeSelect.value;
    Array.from(entitySelect.options).forEach((option) => {
      if (!option.value) return;
      const matches = option.getAttribute("data-home") === home;
      option.disabled = !matches;
      option.hidden = !matches;
    });
    let selected = entitySelect.options[entitySelect.selectedIndex];
    if (!selected || selected.disabled || !selected.value) {
      entitySelect.value = "";
      selected = entitySelect.options[0];
    }
    const entity = selected && !selected.disabled ? selected.value : "";
    if (entityId) setText(entityId, entity || "Choose an entity");
    if (preview) {
      setText(
        preview,
        (entity && selected.getAttribute("data-preview")) ||
          card.getAttribute("data-choose-preview") || ""
      );
    }
    if (!button) return;
    button.setAttribute("data-recipe-home", home);
    button.setAttribute("data-recipe-entity", entity);
    button.disabled = !home || !entity;
    setText(button, home && entity ? "Enable in " + home : "Choose home and entity");
  };

  const setPackStatus = (message, isError) => {
    if (!homePackStatus) return;
    setText(homePackStatus, message || "");
    homePackStatus.className = "offgrid-home-recipe-status" +
      (isError ? " offgrid-home-recipe-error" : "");
    if (message) homePackStatus.removeAttribute("hidden");
    else homePackStatus.setAttribute("hidden", "");
  };

  const renderHomePackList = (packs) => {
    homePacks = Array.isArray(packs) ? packs : [];
    if (!homePackList) return;
    if (!homePacks.length) {
      homePackList.innerHTML =
        '<p class="offgrid-home-recipe-empty">Recipe packs are unavailable right now.</p>';
      return;
    }
    homePackList.innerHTML = homePacks.map((pack) => {
      const id = pack && pack.id ? String(pack.id) : "";
      const title = pack.title || id || "Recipe pack";
      const summary = pack.summary || "";
      const recipes = Array.isArray(pack.recipes) ? pack.recipes.length : 0;
      const active = Boolean(activePackId) && activePackId === id;
      return '<article class="offgrid-pack-card' +
        (active ? " offgrid-pack-card-active" : "") +
        '" data-pack="' + escape(id) + '">' +
        '<div class="offgrid-pack-card-head"><strong>' + escape(title) +
        '</strong><span>' + escape(recipes + " recipe" + (recipes === 1 ? "" : "s")) +
        '</span></div>' +
        '<p>' + escape(summary) + "</p>" +
        '<button type="button" class="offgrid-secondary" data-pack-open="' +
        escape(id) + '">' + (active ? "Showing pack" : "Open pack") +
        "</button></article>";
    }).join("");
  };

  const renderPackDetail = (pack) => {
    if (!homePackDetail || !pack) return;
    const title = pack.title || pack.id || "Recipe pack";
    const subtitle = pack.subtitle || "";
    const prereqs = Array.isArray(pack.prerequisites) ? pack.prerequisites : [];
    const defaults = Array.isArray(pack.safe_defaults) ? pack.safe_defaults : [];
    const recipes = Array.isArray(pack.recipes) ? pack.recipes : [];
    const rehearsal = pack.rehearsal && typeof pack.rehearsal === "object"
      ? pack.rehearsal
      : {};
    const inputs = Array.isArray(rehearsal.inputs) ? rehearsal.inputs : [];
    const prereqMarkup = prereqs.map((item) =>
      '<li><strong>' + escape(item.label || item.id || "Prerequisite") +
      '</strong><span class="offgrid-pack-tag">' +
      (item.required ? "required" : "optional") + "</span>" +
      (item.detail ? '<p>' + escape(item.detail) + "</p>" : "") + "</li>"
    ).join("");
    const defaultMarkup = defaults.map((item) =>
      '<li><strong>' + escape(item.label || item.id || "Default") +
      "</strong>: " + escape(item.value || "") +
      (item.why ? '<p>' + escape(item.why) + "</p>" : "") + "</li>"
    ).join("");
    const recipeMarkup = recipes.map((item) => {
      const fixedRecipe = item.fixed_recipe ? String(item.fixed_recipe) : "";
      const fixedMarkup = fixedRecipe
        ? '<div class="offgrid-pack-fixed">' +
          "<p>This outcome matches the fixed Home tab card. Use the Enable or Remove button on that card; the pack never writes.</p>" +
          '<button type="button" class="offgrid-secondary" data-pack-fixed-card="' +
          escape(fixedRecipe) + '">Show fixed Home card</button></div>'
        : "";
      return '<div class="offgrid-pack-recipe"><strong>' +
        escape(item.title || item.id || "Recipe") + "</strong>" +
        (item.trigger ? '<p>When: ' + escape(item.trigger) + "</p>" : "") +
        (item.action ? '<p>Then: ' + escape(item.action) + "</p>" : "") +
        (item.explanation ? '<p>' + escape(item.explanation) + "</p>" : "") +
        fixedMarkup + "</div>";
    }).join("");
    const inputMarkup = inputs.map((input) => {
      const key = String(input.key || "");
      const label = input.label || key;
      const unit = input.unit ? " (" + input.unit + ")" : "";
      const note = input.note ? "<small>" + escape(input.note) + "</small>" : "";
      if (input.kind === "bool") {
        return '<label class="offgrid-pack-check"><input type="checkbox" data-pack-input="' +
          escape(key) + '" data-pack-kind="bool"' +
          (input.default ? " checked" : "") + "><span>" + escape(label) +
          "</span></label>" + note;
      }
      return '<label class="offgrid-pack-field"><span>' +
        escape(label + unit) +
        '</span><input type="number" data-pack-input="' + escape(key) +
        '" data-pack-kind="number" value="' + escape(String(input.default)) +
        '" min="' + escape(String(input.min)) + '" max="' +
        escape(String(input.max)) + '" step="' +
        escape(String(input.step || 1)) + '"></label>' + note;
    }).join("");
    homePackDetail.innerHTML =
      '<div class="offgrid-pack-detail-head"><div><strong>' + escape(title) +
      '</strong><span>' + escape(subtitle) + "</span></div>" +
      '<button type="button" class="offgrid-secondary" data-pack-close>Close</button></div>' +
      '<p class="offgrid-pack-explain">' + escape(pack.explanation || "") + "</p>" +
      '<p class="offgrid-pack-explain">Offline guide and rehearsal only. This pack does not enable automations; the fixed Home tab cards are the only automations OffGrid writes. A fixed card button only jumps to that existing card.</p>' +
      '<section><h4>Prerequisites</h4><ul class="offgrid-pack-list">' +
      prereqMarkup + "</ul></section>" +
      '<section><h4>Safe defaults</h4><ul class="offgrid-pack-list">' +
      defaultMarkup + "</ul></section>" +
      '<section><h4>Recipes</h4><div class="offgrid-pack-recipes">' +
      recipeMarkup + "</div></section>" +
      '<section class="offgrid-pack-rehearsal"><h4>Rehearsal — ' +
      escape(rehearsal.title || "Rehearsal") + "</h4>" +
      '<p>' + escape(rehearsal.intro || "") + "</p>" +
      '<div class="offgrid-pack-inputs">' + inputMarkup + "</div>" +
      '<div class="offgrid-pack-actions"><button type="button" data-pack-rehearse>Run rehearsal</button></div>' +
      '<div class="offgrid-pack-result" data-pack-result aria-live="polite"></div></section>';
    homePackDetail.removeAttribute("hidden");
  };

  const openHomePack = (packId) => {
    if (!packId || !homePackDetail) return;
    const pack = homePacks.find((item) => item && item.id === packId);
    if (!pack) {
      setPackStatus("Recipe pack not found in the local catalog.", true);
      return;
    }
    activePackId = packId;
    setPackStatus("");
    renderHomePackList(homePacks);
    renderPackDetail(pack);
    if (homePackDetail.scrollIntoView) {
      homePackDetail.scrollIntoView({ block: "nearest" });
    }
  };

  const renderPackRehearsal = (result) => {
    const target = homePackDetail
      ? homePackDetail.querySelector("[data-pack-result]")
      : null;
    if (!target) return;
    const outcomes = result && Array.isArray(result.outcomes)
      ? result.outcomes
      : [];
    if (!outcomes.length) {
      target.innerHTML =
        '<p class="offgrid-home-recipe-error">The rehearsal returned no outcomes.</p>';
      return;
    }
    const inputLine = (Array.isArray(result.inputs) ? result.inputs : [])
      .map((item) => escape((item.label || item.key || "Input") + ": " + (item.text || "")))
      .join(" · ");
    const outcomeMarkup = outcomes.map((outcome) => {
      const triggered = Boolean(outcome.triggered);
      const checks = (Array.isArray(outcome.checks) ? outcome.checks : [])
        .map((check) =>
          '<li class="' + (check.met ? "offgrid-pack-met" : "offgrid-pack-unmet") +
          '">' + (check.met ? "met" : "not met") + " — " +
          escape(check.check || "") + "</li>"
        ).join("");
      return '<article class="offgrid-pack-outcome ' +
        (triggered ? "offgrid-pack-triggered" : "offgrid-pack-clear") +
        '"><div class="offgrid-pack-outcome-head"><strong>' +
        escape(outcome.title || "Outcome") + "</strong><span>" +
        (triggered ? "Would trigger" : "Would not trigger") + "</span></div>" +
        "<ul>" + checks + "</ul>" +
        '<p>' + escape(outcome.result || "") + "</p>" +
        (outcome.explanation
          ? '<p class="offgrid-pack-why">' + escape(outcome.explanation) + "</p>"
          : "") + "</article>";
    }).join("");
    target.innerHTML =
      '<p class="offgrid-pack-input-summary"><strong>Inputs:</strong> ' +
      inputLine + "</p>" + outcomeMarkup +
      '<p class="offgrid-pack-note">' +
      escape(result.note || "Rehearsal only. Nothing was changed.") + "</p>";
  };

  const rehearseActivePack = async () => {
    if (!homePackDetail || !activePackId) return;
    const button = homePackDetail.querySelector("button[data-pack-rehearse]");
    const resultTarget = homePackDetail.querySelector("[data-pack-result]");
    if (!button) return;
    const inputs = {};
    const fields = homePackDetail.querySelectorAll("[data-pack-input]");
    for (const field of Array.from(fields)) {
      const key = field.getAttribute("data-pack-input");
      if (!key) continue;
      if (field.getAttribute("data-pack-kind") === "bool") {
        inputs[key] = Boolean(field.checked);
        continue;
      }
      const raw = String(field.value || "").trim();
      const labelEl = field.closest("label");
      const label = labelEl ? labelEl.textContent.trim() : key;
      if (!raw) {
        setPackStatus("Enter a value for " + label + ".", true);
        return;
      }
      const numeric = Number(raw);
      if (!Number.isFinite(numeric)) {
        setPackStatus("Enter a number for " + label + ".", true);
        return;
      }
      inputs[key] = numeric;
    }
    setPackStatus("");
    busy(button, true, "Rehearsing…");
    try {
      const result = await postJson("/v1/offgrid/home/packs/rehearse", {
        id: activePackId,
        inputs: inputs,
      });
      renderPackRehearsal(result);
    } catch (error) {
      if (resultTarget) resultTarget.innerHTML = "";
      setPackStatus(error.message || "The rehearsal could not run.", true);
    } finally {
      busy(button, false);
    }
  };

  const loadHomePacks = async () => {
    if (!homePackList) return;
    try {
      const response = await fetch("/v1/offgrid/home/packs", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (!response.ok) throw new Error("HTTP " + response.status);
      const data = await response.json();
      const packs = data && Array.isArray(data.packs) ? data.packs : [];
      renderHomePackList(packs);
      setPackStatus("");
      if (activePackId) {
        const pack = homePacks.find((item) => item && item.id === activePackId);
        if (pack) renderPackDetail(pack);
      }
    } catch (error) {
      renderHomePackList([]);
      setPackStatus("Off-grid recipe packs are unavailable in this Studio.", true);
    }
  };

  const showFixedHomeCard = (recipeId, retried) => {
    if (!recipeId || !homeRecipeList) {
      setPackStatus(
        "The fixed Home card is not available in this Studio. Open the Home tab and try again.",
        true
      );
      return;
    }
    let card = null;
    Array.from(homeRecipeList.querySelectorAll(".offgrid-recipe")).forEach((item) => {
      if (item.getAttribute("data-recipe") === recipeId) card = item;
    });
    if (!card) {
      if (!retried && typeof loadHome === "function") {
        setPackStatus("Loading the fixed Home card...");
        Promise.resolve()
          .then(() => loadHome())
          .then(() => showFixedHomeCard(recipeId, true))
          .catch(() => showFixedHomeCard(recipeId, true));
        return;
      }
      setPackStatus(
        "The fixed Home card is not available in this Studio. Check the Home tab and try again.",
        true
      );
      return;
    }
    Array.from(homeRecipeList.querySelectorAll(".offgrid-recipe-target")).forEach((item) => {
      item.classList.remove("offgrid-recipe-target");
    });
    card.classList.add("offgrid-recipe-target");
    if (card.scrollIntoView) card.scrollIntoView({ block: "center" });
    const button = card.querySelector(
      "button[data-recipe-enable], button[data-recipe-remove]"
    );
    if (button && !button.disabled) {
      try {
        button.focus({ preventScroll: true });
      } catch (error) {
        button.focus();
      }
      setPackStatus(
        "The fixed Home card is highlighted above. Use its Enable or Remove button; the pack did not change Home Assistant."
      );
      return;
    }
    try {
      card.setAttribute("tabindex", "-1");
      card.focus({ preventScroll: true });
    } catch (error) {
      card.focus();
    }
    setPackStatus(
      "The fixed Home card is highlighted above, but its Enable or Remove button is disabled. Read the reason on the card; the pack did not change Home Assistant."
    );
  };

  const hideHomePreview = (restoreSelection) => {
    pendingHome = null;
    if (homePreview) homePreview.setAttribute("hidden", "");
    if (restoreSelection && homeDevices) homeDevices.removeAttribute("hidden");
  };

  const setPhoneError = (message) => {
    if (!phoneError) return;
    setText(phoneError, message || "");
    if (message) phoneError.removeAttribute("hidden");
    else phoneError.setAttribute("hidden", "");
  };

  const clearPhonePairing = (message) => {
    if (phoneExpiryTimer) {
      window.clearInterval(phoneExpiryTimer);
      phoneExpiryTimer = null;
    }
    if (phoneQr) phoneQr.innerHTML = "";
    if (phoneUrl) setText(phoneUrl, "");
    if (phonePairing) {
      if (message) phonePairing.removeAttribute("hidden");
      else phonePairing.setAttribute("hidden", "");
    }
    if (phoneExpiry) setText(phoneExpiry, message || "");
  };

  const renderPhonePairing = (pairing) => {
    if (!pairing || !pairing.url) {
      clearPhonePairing("");
      return;
    }
    if (phoneExpiryTimer) window.clearInterval(phoneExpiryTimer);
    if (phonePairing) phonePairing.removeAttribute("hidden");
    if (phoneQr) phoneQr.innerHTML = pairing.qr_svg || "";
    if (phoneUrl) setText(phoneUrl, pairing.url);
    const deadline = Number(pairing.expires_at) * 1000 || Date.now() + 10 * 60 * 1000;
    const updateExpiry = () => {
      const seconds = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
      if (!seconds) {
        if (phoneExpiryTimer) window.clearInterval(phoneExpiryTimer);
        phoneExpiryTimer = null;
        if (phoneQr) phoneQr.innerHTML = "";
        if (phoneUrl) setText(phoneUrl, "");
        if (phoneExpiry) setText(phoneExpiry, "This code expired. Show a new pairing code.");
        return;
      }
      const minutes = Math.floor(seconds / 60);
      const rest = seconds % 60;
      if (phoneExpiry) {
        setText(phoneExpiry, "Expires in " + minutes + ":" + String(rest).padStart(2, "0") + " · one use only");
      }
    };
    updateExpiry();
    phoneExpiryTimer = window.setInterval(updateExpiry, 1000);
  };

  const busy = (button, active, label) => {
    if (!button) return;
    button.disabled = active;
    if (active) {
      button.dataset.label = button.textContent;
      button.textContent = label;
    } else if (button.dataset.label) {
      button.textContent = button.dataset.label;
      delete button.dataset.label;
    }
  };

  toggle.addEventListener("click", () => {
    const opening = panel.hasAttribute("hidden");
    if (opening) panel.removeAttribute("hidden");
    else panel.setAttribute("hidden", "");
    toggle.setAttribute("aria-expanded", String(opening));
    if (opening && homePanel && homeToggle) {
      homePanel.setAttribute("hidden", "");
      homeToggle.setAttribute("aria-expanded", "false");
    }
    if (opening && phonePanel && phoneToggle) {
      phonePanel.setAttribute("hidden", "");
      phoneToggle.setAttribute("aria-expanded", "false");
    }
    if (opening && modelsPanel && modelsToggle) {
      modelsPanel.setAttribute("hidden", "");
      modelsToggle.setAttribute("aria-expanded", "false");
    }
    if (opening && trainingPanel && trainingToggle) {
      trainingPanel.setAttribute("hidden", "");
      trainingToggle.setAttribute("aria-expanded", "false");
    }
  });

  if (modelsToggle && modelsPanel) {
    modelsToggle.addEventListener("click", () => {
      const opening = modelsPanel.hasAttribute("hidden");
      if (opening) modelsPanel.removeAttribute("hidden");
      else modelsPanel.setAttribute("hidden", "");
      modelsToggle.setAttribute("aria-expanded", String(opening));
      if (opening) {
        panel.setAttribute("hidden", "");
        toggle.setAttribute("aria-expanded", "false");
        if (homePanel && homeToggle) {
          homePanel.setAttribute("hidden", "");
          homeToggle.setAttribute("aria-expanded", "false");
        }
        if (phonePanel && phoneToggle) {
          phonePanel.setAttribute("hidden", "");
          phoneToggle.setAttribute("aria-expanded", "false");
        }
        if (trainingPanel && trainingToggle) {
          trainingPanel.setAttribute("hidden", "");
          trainingToggle.setAttribute("aria-expanded", "false");
        }
        loadModels();
      }
    });
  }

  const setChatOnly = (chatOnly) => {
    const controls = [
      [homeToggle, homePanel],
      [mechanicToggle, mechanicPanel],
      [trainingToggle, trainingPanel],
      [phoneToggle, phonePanel],
      [guidesToggle, guidesPanel],
    ];
    for (const [button, target] of controls) {
      if (button) button.hidden = chatOnly;
      if (target && chatOnly) {
        target.setAttribute("hidden", "");
        if (button) button.setAttribute("aria-expanded", "false");
      }
    }
  };

  const load = async () => {
    try {
      const response = await fetch("/v1/offgrid/info", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (!response.ok) throw new Error("HTTP " + response.status);
      const info = await response.json();
      const chatOnly = info.mode === "chat-only";
      setChatOnly(chatOnly);
      const agents = Array.isArray(info.agents) ? info.agents : [];
      const rows = agents.map((agent) =>
        "<li><b>" + escape(agent.name) + "</b> <span>" + escape(agent.title) + "</span>" +
        (agent.custom ? " <em>custom</em>" : "") + "</li>"
      ).join("");
      setLoading(false);
      setText(
        summary,
        chatOnly
          ? "hub + AI · chat only"
          : (info.model || "auto") + " · " + agents.length + " agents"
      );
      setPanel(
        '<p class="offgrid-workspace">' + escape(info.workspace || "") + "</p>" +
        "<ul>" + rows + "</ul>" +
        (info.warnings && info.warnings.length
          ? '<p class="offgrid-warning">' + escape(info.warnings.join(" ")) + "</p>"
          : "")
      );
      setStatus(
        chatOnly ? "chat only" : "ready",
        "offgrid-status offgrid-ready"
      );
    } catch (error) {
      setLoading(false);
      setText(summary, "start a local model server to chat");
      setPanel(
        '<p class="offgrid-warning">No model answered. Start llama-server, Ollama or LM Studio, ' +
        "then reload this page.</p>"
      );
      setStatus("model offline", "offgrid-status offgrid-offline");
    }
  };

  const loadModels = async () => {
    if (!modelsPanel) return;
    try {
      const response = await fetch("/v1/offgrid/models", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (!response.ok) throw new Error("HTTP " + response.status);
      const payload = await response.json();
      const models = Array.isArray(payload.models) ? payload.models : [];
      renderModels(models);
      setText(modelsStatus, models.length + " named");
      setModelsError((payload.warnings || []).join(" "));
    } catch (error) {
      setText(modelsStatus, "unavailable");
      setModelsError("Model names are unavailable in this Studio.");
    }
  };

  const loadTraining = async (fill) => {
    if (!trainingPanel) return;
    try {
      const response = await fetch("/v1/offgrid/training", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (!response.ok) {
        let message = "HTTP " + response.status;
        try {
          const failure = await response.json();
          if (failure && failure.error && failure.error.message) {
            message = failure.error.message;
          }
        } catch (error) {
          // keep the status message
        }
        throw new Error(message);
      }
      const data = await response.json();
      renderTraining(data);
      if (fill) fillTrainingForm(data.config);
    } catch (error) {
      setText(trainingStatus, "unavailable");
      setTrainingError(error.message || "Training is unavailable in this Studio.");
    }
  };

  const requireLogin = () => {
    const target = window.location.pathname || "/";
    window.location.replace("/login?next=" + encodeURIComponent(target));
  };

  const postJson = async (path, body, { keepalive = false } = {}) => {
    const response = await fetch(path, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(body),
      cache: "no-store",
      keepalive,
    });
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    if (response.status === 401) {
      requireLogin();
      throw new Error("Your Studio session expired. Sign in again.");
    }
    if (!response.ok) {
      const message = data && data.error && data.error.message;
      throw new Error(message || ("HTTP " + response.status));
    }
    return data || {};
  };

  const loadSession = async () => {
    if (!logout) return;
    try {
      const response = await fetch("/v1/offgrid/session", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (!response.ok) throw new Error("HTTP " + response.status);
      const session = await response.json();
      logout.hidden = !(session.required && session.authenticated);
    } catch (error) {
      logout.hidden = true;
    }
  };

  const renderHomeStatus = (data) => {
    if (!data) return;
    homeState = data;
    const connected = Boolean(data.connected);
    setText(homeStatus, connected ? "connected" : "not connected");
    renderHomeRecipes(data.recipes);
    if (homeConnected) {
      if (connected) homeConnected.removeAttribute("hidden");
      else homeConnected.setAttribute("hidden", "");
    }
    if (homeForm) {
      if (connected) homeForm.setAttribute("hidden", "");
      else homeForm.removeAttribute("hidden");
    }
    if (connected && homePreview) hideHomePreview(false);
    if (!connected && homeDevices) homeDevices.setAttribute("hidden", "");
    const undo = data.undo && data.undo.available;
    if (homeUndo) {
      homeUndo.hidden = !undo;
      if (undo) {
        setText(homeUndo, "Undo connection to " + (data.undo.device || "this home"));
      }
    }
    if (connected && homeConnectedSummary) {
      const devices = Array.isArray(data.devices) ? data.devices : [];
      const policy = data.policy === "auto"
        ? "control allowed"
        : data.policy === "ask"
          ? "asks before switching"
          : "read-only";
      const rows = devices.map((device) =>
        "<div><b>" + escape(device.name) + "</b> · " +
        escape(String(device.points || 0)) + " device(s) · " +
        escape(device.url || "") + "</div>"
      ).join("");
      homeConnectedSummary.innerHTML =
        rows + '<div class="offgrid-home-hint">Policy: ' + escape(policy) + "</div>";
    }
    const defaults = data.defaults || {};
    if (homeUrl && !homeUrl.value) homeUrl.value = defaults.url || "http://homeassistant.local:8123";
    if (homeName && !homeName.value) homeName.value = defaults.name || "home";
  };

  let homeLoadToken = 0;

  const loadHome = async () => {
    if (!homePanel) return;
    const token = ++homeLoadToken;
    const packsDone = loadHomePacks();
    try {
      const response = await fetch("/v1/offgrid/home", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (!response.ok) throw new Error("HTTP " + response.status);
      const data = await response.json();
      if (token !== homeLoadToken) return;
      renderHomeStatus(data);
      setHomeError("");
    } catch (error) {
      if (token !== homeLoadToken) return;
      setText(homeStatus, "unavailable");
      setHomeError("Home setup is not available in this Studio.");
      renderHomeRecipes([]);
    } finally {
      await packsDone;
    }
  };

  let panicState = null;
  let panicActionsBuilt = false;

  const renderPanic = (data) => {
    if (!data || typeof data !== "object") return;
    panicState = data;
    const status = String(data.status || "idle");
    setText(panicStatus, String(data.status_label || status));
    if (panicTrigger) panicTrigger.disabled = status === "active" || status === "test";
    if (panicStopTest) panicStopTest.hidden = status !== "test";
    if (panicSpeechNote) {
      setText(panicSpeechNote, data.speech_note || "Speech is recognized only on the device. No audio leaves it.");
    }
    const who = data.who_alerted && typeof data.who_alerted === "object" ? data.who_alerted : {};
    if (panicWho) {
      panicWho.innerHTML = (Array.isArray(who.lines) ? who.lines : []).map((line) =>
        '<li class="offgrid-panic-item">' + escape(line) + "</li>"
      ).join("") || '<li class="offgrid-panic-item">Open setup below to add trusted contacts.</li>';
    }
    if (panicVolunteers) {
      panicVolunteers.innerHTML = (Array.isArray(who.volunteer_lines) ? who.volunteer_lines : []).map((line) =>
        '<li class="offgrid-panic-item">' + escape(line) + "</li>"
      ).join("") || '<li class="offgrid-panic-item">No opt-in volunteers in the Neighbor Skill Map.</li>';
    }
    if (panicEmergency) {
      setText(
        panicEmergency,
        data.emergency_note || who.emergency_note || "OffGrid does not call emergency services automatically."
      );
    }
    if (panicProfile) {
      const profiles = Array.isArray(data.profiles) ? data.profiles : [];
      const chosen = String(data.default_profile || "");
      panicProfile.innerHTML = profiles.map((item) =>
        '<option value="' + escape(item.id) + '"' +
        (item.id === chosen ? " selected" : "") + ">" +
        escape(item.name) + " (" + escape((item.actions || []).map((a) => a.kind).join(", ")) + ")" +
        "</option>"
      ).join("");
    }
    if (panicActionList && !panicActionsBuilt) {
      const catalog = Array.isArray(data.actions_catalog) ? data.actions_catalog : [];
      panicActionList.innerHTML = catalog.map((item) =>
        '<label class="offgrid-panic-check"><input type="checkbox" class="offgrid-panic-action" value="' +
        escape(item.kind) + '"> ' + escape(item.label || item.kind) + "</label>"
      ).join("");
      panicActionsBuilt = true;
    }
    const wizard = data.wizard && typeof data.wizard === "object" ? data.wizard : {};
    if (panicWizard) {
      const steps = Array.isArray(wizard.steps) ? wizard.steps : [];
      panicWizard.innerHTML = steps.map((step) =>
        "<li class=\"offgrid-panic-item\">" + (step.done ? "[done] " : "[ ] ") +
        "<b>" + escape(step.title || step.id) + "</b>" + (step.required ? "" : " (optional)") +
        "<br><small>" + escape(step.body || "") + "</small></li>"
      ).join("");
    }
    if (panicWizardNote) {
      if (wizard.completed) {
        setText(panicWizardNote, "Panic setup is complete. Run a test any time.");
      } else {
        const steps = Array.isArray(wizard.steps) ? wizard.steps : [];
        const next = steps.find((step) => step.required && !step.done);
        setText(
          panicWizardNote,
          next
            ? "Next step: " + String(next.title || "") + ". " + String(next.body || "")
            : "All required steps are done. Choose Finish setup."
        );
      }
    }
    if (panicContacts) {
      const contacts = Array.isArray(data.contacts) ? data.contacts : [];
      panicContacts.innerHTML = contacts.map((item) =>
        '<li class="offgrid-panic-item">' + escape(item.name) + " - " + escape(item.channel) + "</li>"
      ).join("") || '<li class="offgrid-panic-item">No trusted contacts yet.</li>';
    }
    if (panicButtons) {
      const buttons = Array.isArray(data.buttons) ? data.buttons : [];
      panicButtons.innerHTML = buttons.map((item) =>
        '<li class="offgrid-panic-item">' + escape(item.label) + " (" + escape(item.kind) + ", " +
        escape(item.gesture || "press") + ') <button type="button" class="offgrid-secondary" data-panic-button="' +
        escape(item.id) + '">Simulate button event</button></li>'
      ).join("") || '<li class="offgrid-panic-item">No paired buttons yet.</li>';
    }
    if (panicFalseList) {
      const falseAlarms = Array.isArray(data.false_alarms) ? data.false_alarms : [];
      panicFalseList.innerHTML = falseAlarms.map((item) =>
        '<li class="offgrid-panic-item">' + escape(item.at) + " - " + escape(item.reason || "") + "</li>"
      ).join("") || '<li class="offgrid-panic-item">No false alarms logged.</li>';
    }
    if (panicAudit) {
      const entries = Array.isArray(data.audit) ? data.audit.slice(0, 12) : [];
      panicAudit.innerHTML = entries.map((entry) =>
        '<li class="offgrid-panic-item">' + escape(entry.at || "") + " - " + escape(entry.event || "") +
        (entry.test ? " [test]" : "") + ": " + escape(entry.detail || "") + "</li>"
      ).join("") || '<li class="offgrid-panic-item">No panic events yet.</li>';
    }
  };

  const loadPanic = async () => {
    if (!panicStatus) return;
    try {
      const response = await fetch("/v1/offgrid/panic", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (!response.ok) throw new Error("HTTP " + response.status);
      renderPanic(await response.json());
    } catch (error) {
      setText(panicStatus, "unavailable");
      if (panicMessage) {
        setText(panicMessage, "The panic system is not available in this Studio.");
      }
    }
  };

  const panicAction = async (payload) => {
    try {
      const data = await postJson("/v1/offgrid/panic", payload);
      if (panicMessage) setText(panicMessage, String((data && data.message) || ""));
      await loadPanic();
      return data || {};
    } catch (error) {
      if (panicMessage) {
        setText(panicMessage, String((error && error.message) || "The panic action failed."));
      }
      return null;
    }
  };

  if (panicTrigger) {
    panicTrigger.addEventListener("click", () => {
      panicAction({
        action: "trigger",
        source: "hub_button",
        tier: "hub",
        long_press: Boolean(panicLongPress && panicLongPress.checked),
      });
    });
  }
  if (panicTest) panicTest.addEventListener("click", () => panicAction({ action: "test", tier: "hub" }));
  if (panicStopTest) panicStopTest.addEventListener("click", () => panicAction({ action: "stop_test" }));
  if (panicRefresh) panicRefresh.addEventListener("click", () => loadPanic());
  if (panicCancelForm) {
    panicCancelForm.addEventListener("submit", (event) => {
      if (event && event.preventDefault) event.preventDefault();
      const passphrase = String((panicCancelPassphrase && panicCancelPassphrase.value) || "");
      if (!passphrase) {
        if (panicMessage) setText(panicMessage, "Enter the cancel passphrase first.");
        return;
      }
      panicAction({ action: "cancel", passphrase: passphrase });
      if (panicCancelPassphrase) panicCancelPassphrase.value = "";
    });
  }
  if (panicImOk) panicImOk.addEventListener("click", () => panicAction({ action: "im_ok" }));
  if (panicSpeechForm) {
    panicSpeechForm.addEventListener("submit", (event) => {
      if (event && event.preventDefault) event.preventDefault();
      const transcript = String((panicSpeechText && panicSpeechText.value) || "").trim();
      if (!transcript) {
        if (panicMessage) setText(panicMessage, "Type the spoken phrase first.");
        return;
      }
      panicAction({ action: "speech", transcript: transcript, tier: "hub", device_local: true });
      if (panicSpeechText) panicSpeechText.value = "";
    });
  }
  if (panicProfileUse) {
    panicProfileUse.addEventListener("click", () => {
      const profileId = String((panicProfile && panicProfile.value) || "");
      if (profileId) panicAction({ action: "set_default_profile", profile_id: profileId });
    });
  }
  if (panicProfile) {
    panicProfile.addEventListener("change", () => {
      const profileId = String(panicProfile.value || "");
      if (!profileId) return;
      postJson("/v1/offgrid/panic", { action: "who_alerted", profile_id: profileId })
        .then((data) => {
          if (!data || data.ok === false) return;
          const who = data && typeof data === "object" ? data : {};
          if (panicWho) {
            panicWho.innerHTML = (Array.isArray(who.lines) ? who.lines : []).map((line) =>
              '<li class="offgrid-panic-item">' + escape(line) + "</li>"
            ).join("") || '<li class="offgrid-panic-item">Open setup below to add trusted contacts.</li>';
          }
          if (panicVolunteers) {
            panicVolunteers.innerHTML = (Array.isArray(who.volunteer_lines) ? who.volunteer_lines : []).map((line) =>
              '<li class="offgrid-panic-item">' + escape(line) + "</li>"
            ).join("") || '<li class="offgrid-panic-item">No opt-in volunteers in the Neighbor Skill Map.</li>';
          }
          if (panicEmergency) {
            setText(panicEmergency, who.emergency_note || "OffGrid does not call emergency services automatically.");
          }
        })
        .catch(() => {});
    });
  }
  if (panicSaveProfile) {
    panicSaveProfile.addEventListener("click", () => {
      const name = String((panicProfileName && panicProfileName.value) || "").trim();
      if (!name) {
        if (panicMessage) setText(panicMessage, "Give the response profile a short name first.");
        return;
      }
      if (!panicActionList || typeof panicActionList.querySelectorAll !== "function") return;
      const device = String((panicBuilderDevice && panicBuilderDevice.value) || "").trim();
      const point = String((panicBuilderPoint && panicBuilderPoint.value) || "").trim();
      const value = String((panicBuilderValue && panicBuilderValue.value) || "").trim();
      const target = String((panicBuilderTarget && panicBuilderTarget.value) || "").trim();
      const contact = String((panicBuilderContact && panicBuilderContact.value) || "").trim();
      const actions = [];
      Array.from(panicActionList.querySelectorAll("input.offgrid-panic-action:checked")).forEach((input) => {
        const kind = String(input.value || "");
        const params = {};
        if (kind === "alarm_lights" || kind === "lock_unlock" || kind === "valve_power") {
          if (device) params.device = device;
          if (point) params.point = point;
          if (value) params.value = value;
        } else if (kind === "rover_drone_look" && target) {
          params.target = target;
        } else if (kind === "call_text" && contact) {
          params.contact = contact;
        }
        actions.push({ kind: kind, params: params });
      });
      if (!actions.length) {
        if (panicMessage) setText(panicMessage, "Choose at least one action for the profile.");
        return;
      }
      panicAction({ action: "save_profile", name: name, description: "Built in Studio Home", actions: actions });
    });
  }
  if (panicSaveSetup) {
    panicSaveSetup.addEventListener("click", () => {
      const payload = { action: "save_phrases" };
      let count = 0;
      const pairs = [
        ["panic_phrase", panicSetPanic],
        ["duress_phrase", panicSetDuress],
        ["cancel_passphrase", panicSetCancel],
        ["duress_cancel_passphrase", panicSetDuressCancel],
      ];
      pairs.forEach(([key, input]) => {
        const value = String((input && input.value) || "").trim();
        if (value) {
          payload[key] = value;
          count += 1;
        }
      });
      if (!count) {
        if (panicMessage) setText(panicMessage, "Enter at least one phrase or passphrase first.");
        return;
      }
      panicAction(payload).then((data) => {
        if (data && data.ok) {
          pairs.forEach(([, input]) => {
            if (input) input.value = "";
          });
        }
      });
    });
  }
  if (panicAddContact) {
    panicAddContact.addEventListener("click", () => {
      const name = String((panicContactName && panicContactName.value) || "").trim();
      if (!name) {
        if (panicMessage) setText(panicMessage, "Type the contact name first.");
        return;
      }
      const channel = String((panicContactChannel && panicContactChannel.value) || "companion");
      const contacts = Array.isArray(panicState && panicState.contacts)
        ? panicState.contacts.slice()
        : [];
      contacts.push({ name: name, channel: channel });
      panicAction({ action: "save_contacts", contacts: contacts }).then((data) => {
        if (data && data.ok && panicContactName) panicContactName.value = "";
      });
    });
  }
  if (panicPairButton) {
    panicPairButton.addEventListener("click", () => {
      const label = String((panicButtonLabel && panicButtonLabel.value) || "").trim();
      if (!label) {
        if (panicMessage) setText(panicMessage, "Give the button a short name first.");
        return;
      }
      panicAction({
        action: "pair_button",
        kind: String((panicButtonKind && panicButtonKind.value) || "zigbee"),
        label: label,
        gesture: String((panicButtonGesture && panicButtonGesture.value) || "press"),
      }).then((data) => {
        if (data && data.ok && panicButtonSteps) {
          const steps = Array.isArray(data.pairing_steps) ? data.pairing_steps : [];
          panicButtonSteps.innerHTML = steps.map((step) =>
            '<li class="offgrid-panic-item">' + escape(step) + "</li>"
          ).join("") + '<li class="offgrid-panic-item">' + escape(data.note || "") + "</li>";
          if (panicButtonLabel) panicButtonLabel.value = "";
        }
      });
    });
  }
  if (panicButtons) {
    panicButtons.addEventListener("click", (event) => {
      const target = event && event.target;
      const buttonId = target && typeof target.getAttribute === "function"
        ? target.getAttribute("data-panic-button")
        : "";
      if (!buttonId) return;
      panicAction({
        action: "button_event",
        button_id: buttonId,
        long_press: Boolean(panicButtonLong && panicButtonLong.checked),
      });
    });
  }
  if (panicFalseForm) {
    panicFalseForm.addEventListener("submit", (event) => {
      if (event && event.preventDefault) event.preventDefault();
      const reason = String((panicFalseReason && panicFalseReason.value) || "").trim();
      const passphrase = String((panicCancelPassphrase && panicCancelPassphrase.value) || "");
      panicAction({ action: "false_alarm", reason: reason, passphrase: passphrase });
    });
  }
  if (panicCompleteWizard) {
    panicCompleteWizard.addEventListener("click", () => panicAction({ action: "complete_wizard" }));
  }

  const renderPhoneStatus = (data) => {
    const running = Boolean(data && data.running);
    const paired = Number(data && data.paired) || 0;
    setText(
      phoneStatus,
      running ? (paired ? "running · " + paired + " paired" : "running") : "not running"
    );
    if (phoneStop) phoneStop.hidden = !running;
    if (phoneStart) setText(phoneStart, running ? "New pairing code" : "Show pairing code");
    if (data && data.pairing) {
      renderPhonePairing(data.pairing);
    } else {
      clearPhonePairing("");
    }
  };

  const loadPhone = async () => {
    if (!phonePanel) return;
    try {
      const response = await fetch("/v1/offgrid/phone", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (!response.ok) throw new Error("HTTP " + response.status);
      renderPhoneStatus(await response.json());
      setPhoneError("");
    } catch (error) {
      setText(phoneStatus, "unavailable");
      setPhoneError("Phone access is not available in this Studio.");
    }
  };

  const renderEntities = (entities) => {
    if (!homeEntities) return;
    const groups = {};
    entities.forEach((entity) => {
      const group = entity.group || "Devices";
      if (!groups[group]) groups[group] = [];
      groups[group].push(entity);
    });
    const order = ["Lights & switches", "Sensors", "Numbers"];
    const names = Object.keys(groups).sort((a, b) => {
      const left = order.indexOf(a);
      const right = order.indexOf(b);
      if (left === -1 && right === -1) return a.localeCompare(b);
      if (left === -1) return 1;
      if (right === -1) return -1;
      return left - right;
    });
    homeEntities.innerHTML = names.map((name) => {
      const rows = groups[name].map((entity) => {
        const checked = entity.selected ? " checked" : "";
        const value = entity.state || "no value";
        const kind = entity.writable ? "switchable" : "read-only";
        return '<label class="offgrid-entity"><input type="checkbox" data-entity="' +
          escape(entity.entity_id) + '"' + checked + "><span><b>" +
          escape(entity.name) + "</b><small>" + escape(value) + " · " +
          escape(entity.entity_id) + " · " + kind + "</small></span></label>";
      }).join("");
      return '<div class="offgrid-home-group">' + escape(name) + "</div>" + rows;
    }).join("");
  };

  const renderHomePreview = (result) => {
    if (!homePreview) return;
    const devices = Array.isArray(result.entities) ? result.entities : [];
    const changes = Array.isArray(result.changes) ? result.changes : [];
    if (homePreviewSummary) {
      homePreviewSummary.innerHTML = changes.map((change) =>
        "<div>" + escape(change) + "</div>"
      ).join("");
    }
    if (homePreviewList) {
      homePreviewList.innerHTML = devices.map((device) => {
        const access = device.access || (device.writable ? "control" : "read-only");
        const accessLabel = access === "ask" ? "asks before switching" : access;
        return "<li><b>" + escape(device.name || device.entity_id) + "</b><small>" +
          escape(device.entity_id) + " · " + escape(device.kind || "device") + " · " +
          escape(accessLabel) + "</small></li>";
      }).join("") || "<li>No devices selected.</li>";
    }
    if (homePreviewNote) {
      const writes = Array.isArray(result.writes) ? result.writes : [];
      setText(
        homePreviewNote,
        writes.length
          ? "Writes: " + writes.join(", ") + ". No device is controlled by connecting."
          : "No device is controlled by connecting."
      );
    }
    if (homeConfirm) {
      setText(homeConfirm, result.control ? "Connect and enable" : "Connect read-only");
    }
    if (homeDevices) homeDevices.setAttribute("hidden", "");
    homePreview.removeAttribute("hidden");
  };

  const showSetup = () => {
    hideHomePreview(false);
    if (homeConnected) homeConnected.setAttribute("hidden", "");
    if (homeForm) homeForm.removeAttribute("hidden");
    if (homeDevices) homeDevices.setAttribute("hidden", "");
    if (homeUndo) homeUndo.hidden = true;
    setHomeSuccess("");
    setHomeError("");
    setText(homeStatus, "not connected");
    if (homeToken) homeToken.value = "";
    if (homeControl) homeControl.checked = false;
    if (homeFound) setText(homeFound, "");
    if (homeName) {
      const count = homeState && Array.isArray(homeState.devices)
        ? homeState.devices.length
        : 0;
      homeName.value = count ? "home" + (count + 1) : "home";
    }
    if (homeUrl) homeUrl.focus();
  };

  if (homeForm && homeScan) {
    homeForm.addEventListener("submit", (event) => {
      event.preventDefault();
      homeScan.click();
    });
  }

  if (homePanel && homeToggle) {
    homeToggle.addEventListener("click", () => {
      const opening = homePanel.hasAttribute("hidden");
      if (opening) homePanel.removeAttribute("hidden");
      else homePanel.setAttribute("hidden", "");
      homeToggle.setAttribute("aria-expanded", String(opening));
      if (opening) {
        panel.setAttribute("hidden", "");
        toggle.setAttribute("aria-expanded", "false");
        if (phonePanel && phoneToggle) {
          phonePanel.setAttribute("hidden", "");
          phoneToggle.setAttribute("aria-expanded", "false");
        }
        if (modelsPanel && modelsToggle) {
          modelsPanel.setAttribute("hidden", "");
          modelsToggle.setAttribute("aria-expanded", "false");
        }
        if (trainingPanel && trainingToggle) {
          trainingPanel.setAttribute("hidden", "");
          trainingToggle.setAttribute("aria-expanded", "false");
        }
        loadHome();
        loadPanic();
      }
    });
  }

  if (trainingPanel && trainingToggle) {
    trainingToggle.addEventListener("click", () => {
      const opening = trainingPanel.hasAttribute("hidden");
      if (opening) trainingPanel.removeAttribute("hidden");
      else trainingPanel.setAttribute("hidden", "");
      trainingToggle.setAttribute("aria-expanded", String(opening));
      if (opening) {
        panel.setAttribute("hidden", "");
        toggle.setAttribute("aria-expanded", "false");
        if (homePanel && homeToggle) {
          homePanel.setAttribute("hidden", "");
          homeToggle.setAttribute("aria-expanded", "false");
        }
        if (modelsPanel && modelsToggle) {
          modelsPanel.setAttribute("hidden", "");
          modelsToggle.setAttribute("aria-expanded", "false");
        }
        if (phonePanel && phoneToggle) {
          phonePanel.setAttribute("hidden", "");
          phoneToggle.setAttribute("aria-expanded", "false");
        }
        loadTraining(true);
      }
    });
  }

  if (phonePanel && phoneToggle) {
    phoneToggle.addEventListener("click", () => {
      const opening = phonePanel.hasAttribute("hidden");
      if (opening) phonePanel.removeAttribute("hidden");
      else phonePanel.setAttribute("hidden", "");
      phoneToggle.setAttribute("aria-expanded", String(opening));
      if (opening) {
        panel.setAttribute("hidden", "");
        toggle.setAttribute("aria-expanded", "false");
        if (homePanel && homeToggle) {
          homePanel.setAttribute("hidden", "");
          homeToggle.setAttribute("aria-expanded", "false");
        }
        if (modelsPanel && modelsToggle) {
          modelsPanel.setAttribute("hidden", "");
          modelsToggle.setAttribute("aria-expanded", "false");
        }
        if (trainingPanel && trainingToggle) {
          trainingPanel.setAttribute("hidden", "");
          trainingToggle.setAttribute("aria-expanded", "false");
        }
        loadPhone();
      }
    });
  }

  if (phoneStart) {
    phoneStart.addEventListener("click", async () => {
      setPhoneError("");
      busy(phoneStart, true, "Starting…");
      try {
        const pairing = await postJson("/v1/offgrid/phone/pair", {});
        renderPhonePairing(pairing);
        setText(phoneStatus, "running · scan the code");
        if (phoneStop) phoneStop.hidden = false;
      } catch (error) {
        setPhoneError(error.message || "Phone access could not start.");
      } finally {
        busy(phoneStart, false);
        if (phoneStart) {
          setText(phoneStart, phoneStop && !phoneStop.hidden ? "New pairing code" : "Show pairing code");
        }
      }
    });
  }

  if (logout) {
    logout.addEventListener("click", async () => {
      if (
        !window.confirm(
          "Log out of this browser? You must enter the access key again to sign in."
        )
      ) {
        return;
      }
      busy(logout, true, "Signing out…");
      try {
        await postJson("/v1/offgrid/logout", {});
      } catch (error) {
        // The cookie is cleared by the server when it can be reached.  Even if
        // the request failed, send the browser back to the sign-in page.
      }
      window.location.replace("/login");
    });
  }

  if (phoneStop) {
    phoneStop.addEventListener("click", async () => {
      setPhoneError("");
      busy(phoneStop, true, "Stopping…");
      try {
        await postJson("/v1/offgrid/phone/stop", {});
        clearPhonePairing("");
        renderPhoneStatus({ running: false, paired: 0, pairing: null });
      } catch (error) {
        setPhoneError(error.message || "Phone access could not be stopped.");
      } finally {
        busy(phoneStop, false);
        if (phoneStart) setText(phoneStart, "Show pairing code");
      }
    });
  }

  if (homeRecipeList) {
    homeRecipeList.addEventListener("change", (event) => {
      const select = event.target && event.target.closest
        ? event.target.closest("select[data-recipe-home-select], select[data-recipe-entity-select]")
        : null;
      if (!select) return;
      const card = select.closest(".offgrid-recipe");
      if (!card) return;
      if (select.hasAttribute("data-recipe-home-select")) {
        const entities = card.querySelector("[data-recipe-entity-select]");
        if (entities) entities.value = "";
      }
      updateRecipeSelection(card);
    });

    homeRecipeList.addEventListener("click", async (event) => {
      const button = event.target && event.target.closest
        ? event.target.closest(
          "button[data-recipe-enable], button[data-recipe-remove]"
        )
        : null;
      if (!button) return;
      const removing = button.hasAttribute("data-recipe-remove");
      const recipeId = button.getAttribute(
        removing ? "data-recipe-remove" : "data-recipe-enable"
      );
      if (!recipeId) return;
      const expectedHome = button.getAttribute("data-recipe-home") || "";
      const expectedEntity = button.getAttribute("data-recipe-entity") || "";
      setHomeError("");
      setHomeSuccess("");
      setRecipeStatus("");
      busy(button, true, removing ? "Removing…" : "Enabling…");
      try {
        const result = await postJson(
          removing
            ? "/v1/offgrid/home/recipes/remove"
            : "/v1/offgrid/home/recipes/enable",
          {
            id: recipeId,
            home: expectedHome,
            entity: expectedEntity,
          }
        );
        if (result.status) renderHomeStatus(result.status);
        setRecipeStatus(
          result.message || (removing
            ? "Recipe removed from Home Assistant."
            : "Recipe enabled in Home Assistant.")
        );
      } catch (error) {
        setRecipeStatus(
          error.message || (removing
            ? "The recipe could not be removed."
            : "The recipe could not be enabled."),
          true
        );
        loadHome();
      } finally {
        busy(button, false);
      }
    });
  }

  if (homePackList) {
    homePackList.addEventListener("click", (event) => {
      const button = event.target && event.target.closest
        ? event.target.closest("button[data-pack-open]")
        : null;
      if (!button) return;
      openHomePack(button.getAttribute("data-pack-open") || "");
    });
  }

  if (homePackDetail) {
    homePackDetail.addEventListener("click", (event) => {
      const target = event.target && event.target.closest
        ? event.target.closest(
          "button[data-pack-close], button[data-pack-rehearse], button[data-pack-fixed-card]"
        )
        : null;
      if (!target) return;
      if (target.hasAttribute("data-pack-close")) {
        activePackId = "";
        homePackDetail.setAttribute("hidden", "");
        homePackDetail.innerHTML = "";
        setPackStatus("");
        renderHomePackList(homePacks);
        return;
      }
      if (target.hasAttribute("data-pack-fixed-card")) {
        event.preventDefault();
        showFixedHomeCard(target.getAttribute("data-pack-fixed-card") || "");
        return;
      }
      event.preventDefault();
      rehearseActivePack();
    });
  }

  if (homeScan) {
    homeScan.addEventListener("click", async () => {
      const url = homeUrl ? homeUrl.value.trim() : "";
      const token = homeToken ? homeToken.value.trim() : "";
      setHomeError("");
      setHomeSuccess("");
      hideHomePreview(false);
      if (!url) {
        setHomeError("Enter the Home Assistant address.");
        return;
      }
      if (!token) {
        setHomeError(
          "Create a long-lived access token in Home Assistant: Profile → Security."
        );
        return;
      }
      busy(homeScan, true, "Testing…");
      try {
        const result = await postJson("/v1/offgrid/home/scan", {
          url: url,
          token: token,
        });
        const entities = Array.isArray(result.entities) ? result.entities : [];
        if (!entities.length) throw new Error("No supported devices were found.");
        renderEntities(entities);
        if (homeFound) {
          setText(
            homeFound,
            result.count + " supported device(s). Uncheck anything you do not want OffGrid to see."
          );
        }
        if (homeForm) homeForm.setAttribute("hidden", "");
        if (homeDevices) homeDevices.removeAttribute("hidden");
        if (result.truncated) {
          setHomeError(
            "Only the first " + entities.length + " devices are shown. You can connect those now and add the rest later."
          );
        }
      } catch (error) {
        setHomeError(error.message || "The connection test failed.");
      } finally {
        busy(homeScan, false);
      }
    });
  }

  if (homeBack) {
    homeBack.addEventListener("click", () => {
      hideHomePreview(false);
      if (homeDevices) homeDevices.setAttribute("hidden", "");
      if (homeForm) homeForm.removeAttribute("hidden");
      setHomeError("");
    });
  }

  if (homeAdd) {
    homeAdd.addEventListener("click", showSetup);
  }

  if (homeSave) {
    homeSave.addEventListener("click", async () => {
      const selected = homeEntities
        ? Array.from(homeEntities.querySelectorAll("input[data-entity]"))
          .filter((input) => input.checked)
          .map((input) => input.getAttribute("data-entity"))
        : [];
      setHomeError("");
      setHomeSuccess("");
      if (!selected.length) {
        setHomeError("Choose at least one device.");
        return;
      }
      const request = {
        url: homeUrl ? homeUrl.value.trim() : "",
        token: homeToken ? homeToken.value.trim() : "",
        name: homeName ? homeName.value.trim() : "home",
        entities: selected,
        allow_control: Boolean(homeControl && homeControl.checked),
      };
      busy(homeSave, true, "Checking…");
      try {
        const preview = await postJson("/v1/offgrid/home/preview", request);
        pendingHome = request;
        renderHomePreview(preview);
      } catch (error) {
        setHomeError(error.message || "The preview could not be prepared.");
      } finally {
        busy(homeSave, false);
      }
    });
  }

  if (homeConfirm) {
    homeConfirm.addEventListener("click", async () => {
      setHomeError("");
      setHomeSuccess("");
      if (!pendingHome) {
        setHomeError("Preview the changes again before connecting.");
        return;
      }
      busy(homeConfirm, true, "Connecting…");
      try {
        const result = await postJson("/v1/offgrid/home/connect", pendingHome);
        hideHomePreview(false);
        if (homeToken) homeToken.value = "";
        setHomeSuccess(result.message || "Home connected.");
        renderHomeStatus(result.status);
      } catch (error) {
        setHomeError(error.message || "The home could not be connected.");
      } finally {
        busy(homeConfirm, false);
      }
    });
  }

  if (homeCancel) {
    homeCancel.addEventListener("click", () => {
      hideHomePreview(true);
      setHomeError("");
      setHomeSuccess("");
      if (homeSave) homeSave.focus();
    });
  }

  if (homeUndo) {
    homeUndo.addEventListener("click", async () => {
      setHomeError("");
      setHomeSuccess("");
      busy(homeUndo, true, "Undoing…");
      try {
        const result = await postJson("/v1/offgrid/home/undo", {});
        hideHomePreview(false);
        if (homeToken) homeToken.value = "";
        if (homeControl) homeControl.checked = false;
        setHomeSuccess(result.message || "Undid the guided home connection.");
        renderHomeStatus(result.status);
      } catch (error) {
        setHomeError(error.message || "The guided connection could not be undone.");
      } finally {
        busy(homeUndo, false);
      }
    });
  }

  if (modelForm) {
    modelForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!modelName || !modelEndpoint || !modelAdd) return;
      const name = modelName.value.trim();
      const endpoint = modelEndpoint.value.trim();
      const model = modelId ? modelId.value.trim() : "";
      setModelsError("");
      setModelsNote("");
      if (!name) {
        setModelsError("Give the model a name first.");
        modelName.focus();
        return;
      }
      if (!endpoint) {
        setModelsError("Give the model server an endpoint.");
        modelEndpoint.focus();
        return;
      }
      busy(modelAdd, true, "Adding…");
      try {
        const result = await postJson("/v1/offgrid/models", {
          action: "add",
          name: name,
          endpoint: endpoint,
          model: model,
        });
        renderModels(result.models);
        setText(modelsStatus, (result.models || []).length + " named");
        modelName.value = "";
        if (modelId) modelId.value = "";
        setModelsNote(
          result.message + " Reload the page to update the chat model menu."
        );
        if (modelsReload) modelsReload.removeAttribute("hidden");
      } catch (error) {
        setModelsError(error.message || "The model name could not be saved.");
      } finally {
        busy(modelAdd, false);
      }
    });
  }

  if (modelsList) {
    modelsList.addEventListener("click", async (event) => {
      const button =
        event.target && event.target.closest
          ? event.target.closest("button[data-model-remove]")
          : null;
      if (!button) return;
      const name = button.getAttribute("data-model-remove");
      if (!name) return;
      setModelsError("");
      setModelsNote("");
      busy(button, true, "Removing…");
      try {
        const result = await postJson("/v1/offgrid/models", {
          action: "remove",
          name: name,
        });
        renderModels(result.models);
        setText(modelsStatus, (result.models || []).length + " named");
        setModelsNote(
          result.message + " Reload the page to update the chat model menu."
        );
        if (modelsReload) modelsReload.removeAttribute("hidden");
      } catch (error) {
        setModelsError(error.message || "The model name could not be removed.");
      } finally {
        busy(button, false);
      }
    });
  }

  if (modelsReload) {
    modelsReload.addEventListener("click", () => window.location.reload());
  }

  const trainingNumber = (input, fallback) => {
    const value = Number(input && input.value);
    return Number.isFinite(value) ? value : fallback;
  };

  if (trainingForm) {
    trainingForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const paths = (trainingPaths ? trainingPaths.value : "")
        .split(/[\n,]+/)
        .map((part) => part.trim())
        .filter(Boolean);
      setTrainingError("");
      setTrainingNote("");
      if (!paths.length) {
        setTrainingError("Add at least one software path inside the workspace.");
        if (trainingPaths) trainingPaths.focus();
        return;
      }
      const previous = (trainingState && trainingState.config) || {};
      const payload = {
        software_paths: paths,
        hardware: Boolean(trainingHardware && trainingHardware.checked),
        run_tests: Boolean(trainingTests && trainingTests.checked),
        test_command: trainingCommand ? trainingCommand.value.trim() : "",
        model_summary: Boolean(trainingModel && trainingModel.checked),
        accept_diagnostics: Boolean(trainingAccept && trainingAccept.checked),
        interval: trainingNumber(trainingInterval, previous.interval || 3600),
        max_files: trainingNumber(trainingMaxFiles, previous.max_files || 4000),
        keep_reports: trainingNumber(trainingKeep, previous.keep_reports || 50),
        test_timeout: trainingNumber(trainingTimeout, previous.test_timeout || 300),
      };
      busy(trainingSave, true, "Saving…");
      try {
        const data = await postJson("/v1/offgrid/training/setup", payload);
        renderTraining(data);
        fillTrainingForm(data.config);
      } catch (error) {
        setTrainingError(error.message || "Training setup could not be saved.");
      } finally {
        busy(trainingSave, false);
      }
    });
  }

  if (trainingRun) {
    trainingRun.addEventListener("click", async () => {
      setTrainingError("");
      setTrainingNote(
        "Running one training cycle. A configured test may take up to its timeout."
      );
      busy(trainingRun, true, "Running…");
      try {
        const data = await postJson("/v1/offgrid/training/run", {});
        renderTraining(data);
        fillTrainingForm(data.config);
      } catch (error) {
        setTrainingError(error.message || "Training could not run.");
      } finally {
        busy(trainingRun, false);
      }
    });
  }

  if (trainingLessons) {
    trainingLessons.addEventListener("click", async (event) => {
      const button = event.target && event.target.closest
        ? event.target.closest("button[data-training-lesson]")
        : null;
      if (!button) return;
      const action = button.getAttribute("data-training-action");
      const ident = Number(button.getAttribute("data-training-lesson"));
      if (!Number.isFinite(ident)) return;
      setTrainingError("");
      setTrainingNote("");
      busy(button, true, action === "accept" ? "Accepting…" : "Rejecting…");
      try {
        const data = await postJson("/v1/offgrid/training/lessons", {
          action: action,
          ids: [ident],
        });
        renderTraining(data);
      } catch (error) {
        setTrainingError(error.message || "The training lesson could not be updated.");
      } finally {
        busy(button, false);
      }
    });
  }

  load();
  loadSession();
  loadModels();
  loadHome();
  loadPhone();
  window.setInterval(load, 30000);

  /* LAN peer states: a small live list on the hub badge. */
  let peersStopped = !peersPanel;
  let peersInFlight = false;

  const renderPeers = (payload) => {
    const peers = payload.peers || [];
    if (!payload.enabled) {
      peersStopped = true;
      peersPanel.hidden = true;
      return;
    }
    peersPanel.hidden = false;
    let awake = 0;
    let noModel = 0;
    const rows = peers.map((peer) => {
      const ready = peer.awake;
      const reachable = peer.reachable;
      if (ready) awake += 1;
      else if (reachable) noModel += 1;
      const kind = ready ? "awake" : reachable ? "warning" : "asleep";
      const label = ready ? "awake" : reachable ? "no model" : "asleep";
      return (
        '<li class="offgrid-peer offgrid-peer-' + kind + '">' +
        '<span class="offgrid-peer-dot" aria-hidden="true"></span>' +
        '<span class="offgrid-peer-name">' + escape(peer.name) +
        '</span><span class="offgrid-peer-state">' + label + "</span></li>"
      );
    });
    const asleep = peers.length - awake - noModel;
    const rest = [];
    if (asleep) rest.push(asleep + " asleep");
    if (noModel) rest.push(noModel + " no model");
    setText(
      peersState,
      awake + " awake" + (rest.length ? " · " + rest.join(" · ") : "")
    );
    peersList.innerHTML = rows.length
      ? rows.join("")
      : '<li class="offgrid-peer offgrid-peer-empty">No peer registered.</li>';
  };

  const loadPeers = async () => {
    if (peersStopped || peersInFlight) return;
    peersInFlight = true;
    try {
      const response = await fetch("/v1/offgrid/fleet", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (response.status === 503) {
        peersStopped = true;
        peersPanel.hidden = true;
        return;
      }
      if (!response.ok) throw new Error("HTTP " + response.status);
      renderPeers(await response.json());
    } catch (error) {
      if (!peersPanel.hidden) setText(peersState, "unavailable");
    } finally {
      peersInFlight = false;
    }
  };

  loadPeers();
  window.setInterval(loadPeers, 10000);

  /* Mechanic: saved equipment and safe first-step plans. */
  let mechanicItems = [];
  const MECHANIC_KINDS = {
    vehicle: "Vehicle",
    generator: "Generator",
    electrical: "Electrical",
    appliance: "Appliance",
    other: "Other equipment",
  };

  const setMechanicError = (message) => {
    if (!mechanicError) return;
    setText(mechanicError, message || "");
    if (message) mechanicError.removeAttribute("hidden");
    else mechanicError.setAttribute("hidden", "");
  };

  const setMechanicStatus = (message) => {
    setText(mechanicStatus, message || "checking");
  };

  const mechanicLink = (url, label) => {
    const target = String(url || "");
    if (!/^https?:\/\//i.test(target)) return "";
    return '<a href="' + escape(target) + '" target="_blank" rel="noreferrer">' +
      escape(label) + "</a>";
  };

  const mechanicSelected = () =>
    mechanicItems.find((item) => mechanicTarget && item.id === mechanicTarget.value) ||
    null;

  let mechanicRecallAttempt = 0;
  let mechanicRecallChecking = false;
  // Recall results are never saved.  This map lives only in this page.
  const mechanicRecallStatus = new Map();

  const resetMechanicRecall = () => {
    mechanicRecallAttempt += 1;
    mechanicRecallChecking = false;
    if (mechanicRecallConsent) mechanicRecallConsent.setAttribute("hidden", "");
    if (mechanicRecallResult) {
      mechanicRecallResult.innerHTML = "";
      mechanicRecallResult.setAttribute("hidden", "");
    }
    if (mechanicRecallAgree) mechanicRecallAgree.checked = false;
    if (mechanicRecallSend) {
      busy(mechanicRecallSend, false);
      mechanicRecallSend.disabled = true;
    }
    if (mechanicRecallCancel) mechanicRecallCancel.disabled = false;
    if (mechanicRecall) mechanicRecall.disabled = false;
  };

  const renderRecallResult = (result) => {
    if (!mechanicRecallResult) return;
    const data = result || {};
    const rows = Array.isArray(data.results) ? data.results : [];
    const links = Array.isArray(data.links) ? data.links : [];
    const warningAgency = data.agency || "NHTSA";
    let html =
      "<h4>Official recall check" +
      (data.agency ? " — " + escape(data.agency) : "") +
      "</h4>";
    if (data.urgent_warning && data.urgent_warning.count) {
      html +=
        '<div class="offgrid-mechanic-recall-warning" role="alert">' +
        "<strong>" +
        escape(
          data.urgent_warning.message ||
            warningAgency + " marked an urgent recall campaign."
        ) +
        "</strong> " +
        mechanicLink(
          data.urgent_warning.url ||
            (warningAgency === "CPSC"
              ? "https://www.cpsc.gov/Recalls"
              : "https://www.nhtsa.gov/recalls"),
          data.urgent_warning.label ||
            "Official " +
              warningAgency +
              (data.urgent_warning.count === 1 ? " notice" : " page")
        ) +
        "</div>";
    }
    html +=
      '<p class="offgrid-mechanic-recall-meta">' +
      escape(data.online ? "Online result" : "No online result") +
      (data.checked_at
        ? (data.online ? " · checked " : " · attempted ") +
          escape(data.checked_at)
        : "") +
      "</p>" +
      "<p>" + escape(data.message || "No online result.") + "</p>";
    if (data.all_campaigns && data.all_campaigns.url) {
      html +=
        '<p class="offgrid-mechanic-recall-more">' +
        mechanicLink(
          data.all_campaigns.url,
          data.all_campaigns.label || "All campaigns on NHTSA"
        ) +
        "</p>";
    }
    if (data.sent === false) {
      html +=
        '<p class="offgrid-mechanic-recall-meta">No data was sent.</p>';
    }
    if (rows.length) {
      html +=
        '<ul class="offgrid-mechanic-recall-results">' +
        rows.map((row) => {
          let item = "<li>";
          if (row.urgent_note) {
            item +=
              '<strong class="offgrid-mechanic-recall-urgent">' +
              escape(row.urgent_note) +
              "</strong><br>";
          }
          item +=
            "<strong>" + escape(row.id || "Recall") + "</strong> — " +
            escape(row.title || "");
          if (row.date) {
            item += ' <span class="offgrid-mechanic-recall-meta">(' +
              escape(row.date) + ")</span>";
          }
          if (row.summary) item += "<br>" + escape(row.summary);
          if (row.consequence) {
            item += "<br><em>Risk:</em> " + escape(row.consequence);
          }
          if (row.remedy) {
            item += "<br><em>Remedy:</em> " + escape(row.remedy);
          }
          if (row.url) {
            item += "<br>" + mechanicLink(row.url, "Official notice");
          }
          const earlierNotices = Array.isArray(row.notices)
            ? row.notices.filter(
                (notice) => notice && notice.id !== row.id,
              )
            : [];
          if (earlierNotices.length) {
            item +=
              '<br><span class="offgrid-mechanic-recall-meta">Earlier official notices:</span>' +
              '<ul class="offgrid-mechanic-recall-notices">' +
              earlierNotices.map((notice) => {
                const entry = notice || {};
                let line = "<li>";
                if (entry.id) {
                  line += "<strong>" + escape(entry.id) + "</strong>";
                }
                if (entry.date) {
                  line += " (" + escape(entry.date) + ")";
                }
                if (entry.url) {
                  line += " " + mechanicLink(entry.url, "Official notice");
                }
                return line + "</li>";
              }).join("") +
              "</ul>";
          }
          return item + "</li>";
        }).join("") +
        "</ul>";
    }
    if (data.query && data.query.url) {
      html +=
        '<p class="offgrid-mechanic-recall-meta">Source: ' +
        mechanicLink(data.query.url, data.agency + " query") +
        "</p>";
    }
    if (links.length) {
      html +=
        '<p><strong>Official links</strong></p><ul class="offgrid-mechanic-recall-links">' +
        links.map((row) =>
          "<li>" + mechanicLink(row.url, row.label) + "</li>"
        ).join("") +
        "</ul>";
    }
    html +=
      '<p class="offgrid-mechanic-recall-meta">' +
      escape(
        data.notice ||
          "This check uses public recall data. Confirm the result on the official page."
      ) +
      "</p>";
    mechanicRecallResult.innerHTML = html;
    mechanicRecallResult.removeAttribute("hidden");
  };

  const showMechanicRecallLinks = () => {
    const item = mechanicSelected();
    if (!item) {
      setMechanicError("Add or choose an equipment item first.");
      return;
    }
    setMechanicError("");
    resetMechanicRecall();
    const info = item.recall || {};
    renderRecallResult({
      equipment: item,
      agency: info.agency || "",
      online: false,
      sent: false,
      message: "Online checks are off. Use these official links.",
      links: Array.isArray(info.links) ? info.links : [],
      results: [],
      notice:
        "No fields were sent. Serial numbers, notes and the manual link are not sent. Results are not saved.",
    });
  };

  const showMechanicRecallConsent = () => {
    const item = mechanicSelected();
    if (!item) {
      setMechanicError("Add or choose an equipment item first.");
      return;
    }
    setMechanicError("");
    resetMechanicRecall();
    const info = item.recall || {};
    if (!info.ready) {
      renderRecallResult({
        equipment: item,
        agency: info.agency || "",
        online: false,
        sent: false,
        message: info.reason || "Add the model number or VIN before checking.",
        links: Array.isArray(info.links) ? info.links : [],
        results: [],
        notice: "No data was sent. Add the missing details, then try again.",
      });
      return;
    }
    const fields = (Array.isArray(info.fields) ? info.fields : []).join(", ");
    if (mechanicRecallConsentText) {
      setText(
        mechanicRecallConsentText,
        "This one-time check sends " +
          (fields || "the saved identifiers") +
          (info.summary ? " (" + info.summary + ")" : "") +
          " to " +
          (info.agency || "the official agency") +
          ". " +
          (info.consent_note || "") +
          " It does not send the serial number, notes or manual link. OffGrid saves only the check date, not the result."
      );
    }
    if (mechanicRecallAgree) mechanicRecallAgree.checked = false;
    if (mechanicRecallSend) mechanicRecallSend.disabled = true;
    if (mechanicRecallConsent) mechanicRecallConsent.removeAttribute("hidden");
  };

  const recallStatusFromResult = (result) => {
    const data = result || {};
    const groups = Number(data.count || 0) || 0;
    const notices = Number(data.notice_count || 0) || 0;
    const count = notices > groups
      ? notices
      : groups || (Array.isArray(data.results) ? data.results.length : 0);
    const noun = notices > groups
      ? (count === 1 ? "notice" : "notices")
      : (count === 1 ? "recall" : "recalls");
    const urgent = Number(
      data.urgent_warning && data.urgent_warning.count
    ) > 0;
    if (data.online && urgent) {
      return {
        tone: "danger",
        label: "Urgent recall",
        title: "Urgent recall warning",
        note:
          (data.urgent_warning.message || "An official recall is urgent.") +
          " This result is not saved and disappears on reload.",
      };
    }
    if (data.online && count) {
      return {
        tone: "warn",
        label: count + " " + noun,
        title: count + " " + noun + " found",
        note:
          (data.message || "The official check found a recall.") +
          " This result is not saved and disappears on reload.",
      };
    }
    if (data.online) {
      return {
        tone: "ok",
        label: "No recalls",
        title: "No recalls found",
        note:
          "The official check found no recalls. This result is not saved " +
          "and disappears on reload.",
      };
    }
    if (data.sent) {
      return {
        tone: "warn",
        label: "Check failed",
        title: "Recall check did not finish",
        note:
          (data.message || "The official service did not answer.") +
          " No result is saved.",
      };
    }
    return null;
  };

  const rememberRecallStatus = (result, fallbackId) => {
    const ident =
      result && result.equipment && result.equipment.id
        ? result.equipment.id
        : fallbackId || "";
    if (!ident) return;
    const status = recallStatusFromResult(result);
    if (status) mechanicRecallStatus.set(ident, status);
  };

  const recallBannerHtml = (banner) => {
    if (!banner || !banner.title) return "";
    return (
      '<div class="offgrid-mechanic-recall-banner is-' +
      escape(banner.tone || "info") +
      '" role="status"><strong>' +
      escape(banner.title) +
      "</strong>" +
      (banner.note ? "<br>" + escape(banner.note) : "") +
      "</div>"
    );
  };

  const updateMechanicPlanBanner = (ident) => {
    if (!mechanicPlan || mechanicPlan.hidden) return;
    if (typeof mechanicPlan.querySelector !== "function") return;
    if (typeof mechanicPlan.insertAdjacentHTML !== "function") return;
    if (mechanicPlan.getAttribute("data-mechanic-plan-id") !== ident) return;
    const status = mechanicRecallStatus.get(ident);
    if (!status) return;
    const html = recallBannerHtml(status);
    const current = mechanicPlan.querySelector(".offgrid-mechanic-recall-banner");
    if (current) current.outerHTML = html;
    else mechanicPlan.insertAdjacentHTML("afterbegin", html);
  };

  const renderMechanicList = () => {
    if (!mechanicList) return;
    if (!mechanicItems.length) {
      mechanicList.innerHTML =
        '<p class="offgrid-mechanic-empty">Add your first vehicle, generator, appliance or electrical item.</p>';
      return;
    }
    mechanicList.innerHTML = mechanicItems.map((item) => {
      const details = [
        MECHANIC_KINDS[item.kind] || item.kind,
        item.year,
        item.make,
        item.model ? "model " + item.model : "",
        item.vin ? "VIN " + item.vin : "",
        item.serial ? "serial " + item.serial : "",
      ].filter(Boolean).map(escape).join(" · ");
      const notes = item.notes
        ? '<small class="offgrid-mechanic-note">' + escape(item.notes) + "</small>"
        : "";
      const recheck = item.recheck && item.recheck.note
        ? '<small class="offgrid-mechanic-recheck' +
          (item.recheck.due ? " is-due" : "") +
          '">' + escape(item.recheck.note) + "</small>"
        : "";
      const manual = mechanicLink(item.manual, "Manual");
      const recallStatus = mechanicRecallStatus.get(item.id);
      const recallBadge = recallStatus
        ? '<span class="offgrid-mechanic-recall-badge is-' +
          escape(recallStatus.tone) + '">' +
          escape(recallStatus.label) + "</span>"
        : "";
      return (
        '<article class="offgrid-mechanic-item" data-mechanic-id="' +
        escape(item.id) + '">' +
        "<strong>" + escape(item.name) + recallBadge + "</strong>" +
        "<small>" + details + (manual ? " · " + manual : "") + "</small>" +
        notes +
        recheck +
        '<div class="offgrid-mechanic-item-actions">' +
        '<button type="button" data-mechanic-diagnose="' + escape(item.id) +
        '">Diagnose</button>' +
        '<button type="button" data-mechanic-remove="' + escape(item.id) +
        '">Remove</button>' +
        "</div></article>"
      );
    }).join("");
  };

  const renderMechanicStatus = () => {
    const due = mechanicItems.filter(
      (item) => item.recheck && item.recheck.due
    ).length;
    setMechanicStatus(
      mechanicItems.length
        ? mechanicItems.length + " saved" + (due ? " · " + due + " recheck due" : "")
        : "none saved"
    );
  };

  const renderMechanic = (snapshot) => {
    if (!mechanicPanel) return;
    mechanicItems = Array.isArray(snapshot.equipment) ? snapshot.equipment : [];
    const activeIds = new Set(mechanicItems.map((item) => item.id));
    for (const ident of mechanicRecallStatus.keys()) {
      if (!activeIds.has(ident)) mechanicRecallStatus.delete(ident);
    }
    mechanicOnlineAllowed = snapshot.online_allowed !== false;
    if (mechanicRecall) {
      mechanicRecall.disabled = false;
      setText(
        mechanicRecall,
        mechanicOnlineAllowed ? "Check official recalls online" : "Show official recall links"
      );
      mechanicRecall.title = mechanicOnlineAllowed
        ? "Ask for consent before sending recall fields"
        : "Online checks are off; show the official links without sending data";
    }
    resetMechanicRecall();
    renderMechanicStatus();
    if (mechanicTarget) {
      const current = mechanicTarget.value;
      mechanicTarget.innerHTML = mechanicItems.length
        ? mechanicItems.map((item) =>
            '<option value="' + escape(item.id) + '">' +
            escape(item.name) + "</option>"
          ).join("")
        : '<option value="">No equipment yet</option>';
      if (mechanicItems.some((item) => item.id === current)) {
        mechanicTarget.value = current;
      }
    }
    renderMechanicList();
  };

  const loadMechanic = async () => {
    if (!mechanicPanel) return;
    setMechanicStatus("checking");
    try {
      const response = await fetch("/v1/offgrid/mechanic", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (response.status === 503) {
        setMechanicStatus("not available");
        return;
      }
      if (!response.ok) throw new Error("HTTP " + response.status);
      renderMechanic(await response.json());
    } catch (error) {
      setMechanicStatus("unavailable");
      setMechanicError(error.message || "The equipment list could not be loaded.");
    }
  };

  const setGuidesError = (message) => {
    if (!guidesError) return;
    setText(guidesError, message || "");
    if (message) guidesError.removeAttribute("hidden");
    else guidesError.setAttribute("hidden", "");
  };

  const setGuidesStatus = (message) => {
    setText(guidesStatus, message || "not checked");
  };

  const GUIDE_LAST_KEY = "offgrid.guides.v1.last";
  let activeGuide = null;
  let guideRequest = 0;
  let guideSaveQueue = Promise.resolve();
  const guideSaveQueued = new Map();
  const guideSaveLatest = new Map();
  const guideSaveRevision = new Map();
  const guideProgressBase = new Map();
  const guideLocalChanges = new Map();
  const guideInFlight = new Map();
  const guideSaveSession =
    "page-" +
    Date.now().toString(36) +
    "-" +
    Math.random().toString(36).slice(2);

  const readLastGuide = () => {
    try {
      return window.localStorage.getItem(GUIDE_LAST_KEY) || "";
    } catch (error) {
      return "";
    }
  };

  const rememberLastGuide = (path) => {
    if (!path) return;
    try {
      window.localStorage.setItem(GUIDE_LAST_KEY, path);
    } catch (error) {
      // The saved list still works when browser storage is off.
    }
  };

  const guideProgressNote = () =>
    "Marks save in a small file beside the guide. They survive a browser reset and move with the guide files.";

  const clearGuideResult = () => {
    activeGuide = null;
    if (!guidesResult) return;
    guidesResult.innerHTML = "";
    guidesResult.setAttribute("hidden", "");
  };

  const revealGuideResult = () => {
    if (!guidesResult || typeof guidesResult.scrollIntoView !== "function") return;
    guidesResult.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const renderGuidesSaved = (rows) => {
    if (!guidesSaved) return;
    if (!rows.length) {
      guidesSaved.innerHTML =
        '<p class="offgrid-guides-empty">No guides saved yet. A build makes a private draft here.</p>';
      return;
    }
    const lastPath = readLastGuide();
    const lastRow = rows.find((row) => row.path === lastPath);
    guidesSaved.innerHTML =
      '<p class="offgrid-guides-saved-label">Saved drafts</p>' +
      '<p class="offgrid-guides-saved-hint">Choose a draft to open it.</p>' +
      (lastRow
        ? '<button type="button" class="offgrid-guides-resume" data-guide-open="' +
          escape(lastRow.path) + '">Resume last checklist: <strong>' +
          escape(lastRow.title) + "</strong></button>"
        : "") +
      "<ul>" +
      rows.map((row) =>
        '<li><button type="button" class="offgrid-guides-open" data-guide-open="' +
        escape(row.path) + '" title="Open this saved draft" aria-label="Open saved guide: ' +
        escape(row.title) + '"><strong>' + escape(row.title) +
        "</strong><span>" + escape(row.path) +
        '</span><b aria-hidden="true">›</b></button></li>'
      ).join("") + "</ul>";
  };

  const setGuideProgressNote = (message, isError) => {
    if (!guidesResult || typeof guidesResult.querySelector !== "function") return;
    const note = guidesResult.querySelector(".offgrid-guides-storage-note");
    if (!note) return;
    note.textContent = message;
    note.classList.toggle("offgrid-guides-progress-error", Boolean(isError));
  };

  const copyGuideMarks = (marks) => {
    const copy = {};
    for (const group of ["checks", "warnings", "parts", "tools", "steps"]) {
      copy[group] = Array.isArray(marks && marks[group])
        ? marks[group].slice()
        : [];
    }
    return copy;
  };

  const guideMarksEqual = (left, right) => {
    for (const group of ["checks", "warnings", "parts", "tools", "steps"]) {
      const a = Array.isArray(left && left[group]) ? left[group].slice().sort() : [];
      const b = Array.isArray(right && right[group])
        ? right[group].slice().sort()
        : [];
      if (a.length !== b.length || a.some((value, index) => value !== b[index])) {
        return false;
      }
    }
    return true;
  };

  const applyGuideMarks = (marks) => {
    if (!guidesResult || typeof guidesResult.querySelectorAll !== "function") {
      return;
    }
    for (const box of guidesResult.querySelectorAll("input[data-guide-group]")) {
      const group = box.getAttribute("data-guide-group") || "";
      const index = Number(box.getAttribute("data-guide-index"));
      box.checked = Boolean(
        Array.isArray(marks && marks[group]) && marks[group].includes(index)
      );
    }
  };

  const rememberGuideBaseline = (guide, progress) => {
    const marks =
      progress && progress.marks && typeof progress.marks === "object"
        ? progress.marks
        : {};
    const revision = Number(progress && progress.revision);
    guideProgressBase.set(guide.relative_path, {
      marks: copyGuideMarks(marks),
      revision: Number.isFinite(revision) && revision > 0 ? revision : 0,
    });
    guideLocalChanges.delete(guide.relative_path);
  };

  const guideMarkKey = (group, index) => group + ":" + index;
  const guideMarkParts = (key) => {
    const at = key.indexOf(":");
    return [key.slice(0, at), Number(key.slice(at + 1))];
  };
  const applyGuideChange = (marks, group, index, checked) => {
    if (!Array.isArray(marks[group])) marks[group] = [];
    const values = marks[group];
    const at = values.indexOf(index);
    if (checked && at < 0) values.push(index);
    if (!checked && at >= 0) values.splice(at, 1);
    values.sort((left, right) => left - right);
  };
  const guideMarksFor = (path, baseMarks) => {
    const marks = copyGuideMarks(baseMarks);
    const changes = guideLocalChanges.get(path);
    if (changes) {
      for (const [key, checked] of changes) {
        const [group, index] = guideMarkParts(key);
        applyGuideChange(marks, group, index, checked);
      }
    }
    return marks;
  };

  const drainGuideSaves = async (path) => {
    try {
      while (true) {
        const pending = guideSaveLatest.get(path);
        if (!pending) break;
        guideSaveLatest.delete(path);
        const base = guideProgressBase.get(path) || { marks: {}, revision: 0 };
        const marks = guideMarksFor(path, base.marks);
        const sentChanges = new Map(guideLocalChanges.get(path) || []);
        const flight = {
          marks: copyGuideMarks(marks),
          baseRevision: base.revision || 0,
          revision: pending.revision,
        };
        guideInFlight.set(path, flight);
        try {
          const saved = await postJson(
            "/v1/offgrid/guides/progress",
            {
              path: pending.guide.relative_path,
              sha256: pending.guide.sha256,
              generation: pending.guide.generation,
              session: pending.session,
              revision: pending.revision,
              base_marks: copyGuideMarks(base.marks),
              base_revision: base.revision || 0,
              marks: marks,
            },
            { keepalive: true },
          );
          const savedMarks =
            saved && saved.marks && typeof saved.marks === "object"
              ? saved.marks
              : marks;
          const savedRevision = Number(saved && saved.revision);
          const wasMerged = Boolean(saved && saved.merged);
          // The confirmed marks are the new starting point for every later
          // save, including a save that was queued while this one was in
          // flight.  Do not wait for the newest local revision to use them.
          guideProgressBase.set(path, {
            marks: copyGuideMarks(savedMarks),
            revision:
              Number.isFinite(savedRevision) && savedRevision > 0
                ? savedRevision
                : 0,
          });
          const changes = guideLocalChanges.get(path);
          if (changes) {
            for (const [key, checked] of sentChanges) {
              if (changes.get(key) !== checked) continue;
              const [group, index] = guideMarkParts(key);
              const savedChecked =
                Array.isArray(savedMarks[group]) &&
                savedMarks[group].includes(index);
              if (savedChecked === checked) changes.delete(key);
            }
            if (!changes.size) guideLocalChanges.delete(path);
          }
          if (
            guideSaveRevision.get(path) === pending.revision &&
            activeGuide &&
            activeGuide.relative_path === pending.guide.relative_path
          ) {
            applyGuideMarks(savedMarks);
            setGuideProgressNote(
              wasMerged || !guideMarksEqual(savedMarks, marks)
                ? "Marks saved. Marks from another tab were merged."
                : guideProgressNote(),
              false
            );
          }
        } catch (error) {
          if (
            activeGuide &&
            activeGuide.relative_path === pending.guide.relative_path
          ) {
            setGuideProgressNote(
              "Marks are not saved: " +
                (error.message || "the progress file could not be written."),
              true
            );
          }
          // A newer local change was queued while this request was in
          // flight.  It contains the full latest local state, so send it
          // instead of stranding it behind the failed request.
          if (!guideSaveLatest.has(path)) break;
        } finally {
          if (guideInFlight.get(path) === flight) {
            guideInFlight.delete(path);
          }
        }
      }
    } finally {
      guideSaveQueued.delete(path);
    }
  };

  const saveGuideMarks = (event) => {
    const guide = activeGuide;
    if (
      !guide ||
      !guide.relative_path ||
      !guide.sha256 ||
      !guide.generation
    ) {
      return;
    }
    const target = event && event.target;
    if (target && typeof target.getAttribute === "function") {
      const group = target.getAttribute("data-guide-group") || "";
      const index = Number(target.getAttribute("data-guide-index"));
      if (group && Number.isFinite(index)) {
        let changes = guideLocalChanges.get(guide.relative_path);
        if (!changes) {
          changes = new Map();
          guideLocalChanges.set(guide.relative_path, changes);
        }
        changes.set(guideMarkKey(group, index), Boolean(target.checked));
      }
    }
    const path = guide.relative_path;
    const revision = (guideSaveRevision.get(path) || 0) + 1;
    guideSaveRevision.set(path, revision);
    guideSaveLatest.set(path, {
      guide: guide,
      session: guideSaveSession,
      revision: revision,
    });
    if (guideSaveQueued.get(path)) return;
    guideSaveQueued.set(path, true);
    guideSaveQueue = guideSaveQueue
      .then(() => drainGuideSaves(path))
      .catch(() => {});
  };

  const flushGuideMarks = () => {
    if (!guideSaveLatest.size) return;
    const pending = Array.from(guideSaveLatest.entries());
    guideSaveLatest.clear();
    for (const [path, item] of pending) {
      const base = guideProgressBase.get(path) || {
        marks: {},
        revision: 0,
      };
      const flight = guideInFlight.get(path);
      // If a save is already in flight, its target is the latest state the
      // server can have for this page.  Use that target as the flush base so
      // the flush removes marks that the in-flight save may have added.  Keep
      // the old base revision so the server still merges remote marks.
      const baseMarks = flight ? flight.marks : base.marks;
      const baseRevision = flight ? flight.baseRevision : base.revision || 0;
      postJson(
        "/v1/offgrid/guides/progress",
        {
          path: item.guide.relative_path,
          sha256: item.guide.sha256,
          generation: item.guide.generation,
          session: item.session,
          revision: item.revision,
          base_marks: copyGuideMarks(baseMarks),
          base_revision: baseRevision,
          marks: guideMarksFor(path, base.marks),
        },
        { keepalive: true },
      ).catch(() => {});
    }
  };

  if (typeof window.addEventListener === "function") {
    window.addEventListener("pagehide", flushGuideMarks);
  }

  const renderGuideResult = (guide, progress = null) => {
    if (!guidesResult) return;
    const items = (rows, className, group) => {
      if (!Array.isArray(rows) || !rows.length) return "";
      return (
        '<ul class="' + className + '">' +
        rows.map((item, index) =>
          '<li><label><input type="checkbox"' +
          ' data-guide-group="' + escape(group) + '" data-guide-index="' +
          index + '"> <span>' + escape(item) + '</span></label></li>'
        ).join("") + "</ul>"
      );
    };
    const steps = Array.isArray(guide.steps) ? guide.steps : [];
    const warnings = Array.isArray(guide.warnings) ? guide.warnings : [];
    const unsafe = Array.isArray(guide.unsafe) ? guide.unsafe : [];
    const checks = Array.isArray(guide.start_checks) ? guide.start_checks : [];
    const parts = Array.isArray(guide.parts) ? guide.parts : [];
    const tools = Array.isArray(guide.tools) ? guide.tools : [];
    guidesResult.innerHTML =
      '<div class="offgrid-guides-result-head"><strong>' +
      escape(guide.title || "Build guide") + "</strong><span>" +
      escape(guide.relative_path || "") + "</span></div>" +
      '<p class="offgrid-guides-draft">Draft saved. Every step is unverified; check it against the official manual.</p>' +
      '<p class="offgrid-guides-hint offgrid-guides-storage-note" role="status" aria-live="polite">' +
      escape(guideProgressNote()) + "</p>" +
      "<h4>Safety checks</h4>" +
      items(checks, "offgrid-guides-checks", "checks") +
      (warnings.length
        ? "<h4>Warnings found</h4>" +
          items(warnings, "offgrid-guides-warnings", "warnings")
        : "") +
      (unsafe.length
        ? '<h4 class="offgrid-guides-unsafe">Do not follow these</h4>' +
          '<ul class="offgrid-guides-unsafe-list">' +
          unsafe.map((item) =>
            '<li><strong>' + escape(item.text) + "</strong><span>" +
            escape((Array.isArray(item.reasons) ? item.reasons : []).join(" ")) +
            "</span></li>"
          ).join("") + "</ul>"
        : "") +
      "<h4>Parts and materials</h4>" +
      (parts.length
        ? items(parts, "offgrid-guides-parts", "parts")
        : '<p class="offgrid-guides-none">None found. Add the parts list from the video or manual.</p>') +
      "<h4>Tools</h4>" +
      (tools.length
        ? items(tools, "offgrid-guides-tools", "tools")
        : '<p class="offgrid-guides-none">None found. Add the tools you will use before you start.</p>') +
      "<h4>Steps</h4>" +
      (steps.length
        ? '<ol class="offgrid-guides-steps">' +
          steps.map((step, index) =>
            '<li><label><input type="checkbox"' +
            ' data-guide-group="steps" data-guide-index="' + index +
            '"> <span>' + escape(step) + '</span></label></li>'
          ).join("") + "</ol>"
        : '<p class="offgrid-guides-none">No clear steps found. Read the transcript again or add your own notes.</p>') +
      '<p class="offgrid-guides-source">Source: ' +
      escape(guide.source || "saved transcript") + "</p>";
    activeGuide = guide;
    const marks =
      progress && progress.marks && typeof progress.marks === "object"
        ? progress.marks
        : {};
    rememberGuideBaseline(guide, progress);
    applyGuideMarks(marks);
    if (typeof guidesResult.querySelectorAll === "function") {
      for (const box of guidesResult.querySelectorAll("input[data-guide-group]")) {
        if (typeof box.addEventListener === "function") {
          box.addEventListener("change", saveGuideMarks);
        }
      }
    }
    rememberLastGuide(guide.relative_path);
    guidesResult.removeAttribute("hidden");
    revealGuideResult();
  };

  const renderSavedMarkdown = (data) => {
    if (!guidesResult) return;
    activeGuide = null;
    guidesResult.innerHTML =
      '<div class="offgrid-guides-result-head"><strong>' +
      escape(data.title || "Saved build guide") + "</strong><span>" +
      escape(data.path || "") + "</span></div>" +
      '<p class="offgrid-guides-draft">This view is read-only. The saved Markdown file holds the checklist.</p>' +
      '<pre class="offgrid-guides-markdown">' +
      escape(data.markdown || "") + "</pre>";
    rememberLastGuide(data.path);
    guidesResult.removeAttribute("hidden");
    revealGuideResult();
  };

  const openSavedGuide = async (path) => {
    if (!path) return;
    const request = ++guideRequest;
    setGuidesError("");
    clearGuideResult();
    setGuidesStatus("opening…");
    try {
      const response = await fetch(
        "/v1/offgrid/guides/content?path=" + encodeURIComponent(path),
        { headers: { Accept: "application/json" }, cache: "no-store" }
      );
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (response.status === 503) {
        if (request === guideRequest) setGuidesStatus("not available");
        return;
      }
      let data = null;
      try {
        data = await response.json();
      } catch (error) {
        data = null;
      }
      if (request !== guideRequest) return;
      if (!response.ok) {
        const message = data && data.error && data.error.message;
        throw new Error(message || "HTTP " + response.status);
      }
      const guide =
        data && data.guide && typeof data.guide === "object"
          ? data.guide
          : null;
      const interactive =
        guide &&
        ["start_checks", "warnings", "parts", "tools", "steps"].some(
          (key) => Array.isArray(guide[key]) && guide[key].length
        );
      if (interactive) {
        guide.relative_path = (data && data.path) || "";
        guide.sha256 = (data && data.sha256) || "";
        guide.generation = (data && data.generation) || "";
        guide.bytes = data && data.bytes;
        renderGuideResult(guide, data.progress);
      } else {
        renderSavedMarkdown(data || {});
      }
      setGuidesStatus("saved draft");
    } catch (error) {
      if (request !== guideRequest) return;
      setGuidesStatus("could not open");
      setGuidesError(error.message || "The saved guide could not be opened.");
    }
  };

  if (guidesSaved) {
    guidesSaved.addEventListener("click", (event) => {
      const target = event.target;
      const button = target && target.closest
        ? target.closest("[data-guide-open]")
        : null;
      if (button) openSavedGuide(button.getAttribute("data-guide-open"));
    });
  }

  const loadGuides = async () => {
    if (!guidesPanel) return;
    setGuidesStatus("checking");
    try {
      const response = await fetch("/v1/offgrid/guides", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        requireLogin();
        return;
      }
      if (response.status === 503) {
        setGuidesStatus("not available");
        return;
      }
      if (!response.ok) throw new Error("HTTP " + response.status);
      const data = await response.json();
      const rows = Array.isArray(data.guides) ? data.guides : [];
      setGuidesError("");
      renderGuidesSaved(rows);
      setGuidesStatus(rows.length ? rows.length + " saved" : "none saved");
    } catch (error) {
      setGuidesStatus("unavailable");
      setGuidesError(error.message || "Saved guides could not be loaded.");
    }
  };

  const buildGuide = async () => {
    if (!guidesPanel) return;
    const file = guidesFile ? guidesFile.value.trim() : "";
    setGuidesError("");
    clearGuideResult();
    if (!file) {
      setGuidesError("Enter a saved transcript path, for example tutorial.txt.");
      if (guidesFile) guidesFile.focus();
      return;
    }
    const request = ++guideRequest;
    busy(guidesBuild, true, "Building…");
    try {
      // A rebuild clears the progress file.  Let any mark save finish first,
      // so an older save cannot put marks back after the clear.
      await guideSaveQueue;
      if (request !== guideRequest) return;
      const guide = await postJson("/v1/offgrid/guides", {
        file: file,
        name: guidesName ? guidesName.value.trim() : "",
        force: Boolean(guidesForce && guidesForce.checked),
      });
      if (request !== guideRequest) return;
      renderGuideResult(guide, { marks: {} });
      if (guidesForce) guidesForce.checked = false;
      await loadGuides();
      setGuidesStatus("draft saved");
    } catch (error) {
      if (request !== guideRequest) return;
      setGuidesStatus("not built");
      setGuidesError(error.message || "The checklist could not be built.");
    } finally {
      busy(guidesBuild, false);
    }
  };

  if (guidesForm) {
    guidesForm.addEventListener("submit", (event) => {
      event.preventDefault();
      buildGuide();
    });
  }

  if (guidesToggle && guidesPanel) {
    guidesToggle.addEventListener("click", () => {
      const opening = guidesPanel.hasAttribute("hidden");
      if (opening) {
        guidesPanel.removeAttribute("hidden");
        for (const [button, target] of [
          [toggle, panel],
          [homeToggle, homePanel],
          [modelsToggle, modelsPanel],
          [phoneToggle, phonePanel],
          [trainingToggle, trainingPanel],
          [mechanicToggle, mechanicPanel],
        ]) {
          if (target) target.setAttribute("hidden", "");
          if (button) button.setAttribute("aria-expanded", "false");
        }
        loadGuides();
      } else {
        guidesPanel.setAttribute("hidden", "");
      }
      guidesToggle.setAttribute("aria-expanded", String(opening));
    });
  }

  const renderMechanicPlan = (plan) => {
    if (!mechanicPlan) return;
    const equipment = plan.equipment || {};
    const list = (items, className) => {
      const rows = Array.isArray(items) ? items : [];
      if (!rows.length) return "";
      return '<ul' + (className ? ' class="' + className + '"' : "") + ">" +
        rows.map((item) => "<li>" + escape(item) + "</li>").join("") + "</ul>";
    };
    const steps = Array.isArray(plan.steps) ? plan.steps : [];
    const references = Array.isArray(plan.references) ? plan.references : [];
    const sessionStatus = equipment.id
      ? mechanicRecallStatus.get(equipment.id)
      : null;
    mechanicPlan.setAttribute("data-mechanic-plan-id", equipment.id || "");
    mechanicPlan.innerHTML =
      "<h4>" + escape(equipment.name || "Equipment") + "</h4>" +
      '<p><strong>Symptom:</strong> ' + escape(plan.symptom || "general inspection") + "</p>" +
      recallBannerHtml(sessionStatus || plan.recall_banner) +
      '<h4 class="offgrid-mechanic-stop">Stop and get help if</h4>' +
      list(plan.stop) +
      "<h4>Safety first</h4>" + list(plan.safety) +
      "<h4>Tools</h4>" + list(plan.tools) +
      "<h4>Checks</h4><ol>" +
      steps.map((step) =>
        "<li><strong>" + escape(step.title) + "</strong><br>" +
        escape(step.detail) + "</li>"
      ).join("") + "</ol>" +
      (plan.manual ? '<p><strong>Manual:</strong> ' + mechanicLink(plan.manual, plan.manual) + "</p>" : "") +
      (plan.manual_note
        ? '<p class="offgrid-mechanic-manual-note">' +
          escape(plan.manual_note) + "</p>"
        : "") +
      (references.length
        ? "<h4>Official lookups</h4><ul>" + references.map((item) =>
            "<li>" + mechanicLink(item.url, item.label) + "</li>"
          ).join("") + "</ul>"
        : "") +
      '<p><strong>' + escape(plan.disclaimer || "This is a safe first plan, not the full service manual.") + "</strong></p>";
    mechanicPlan.removeAttribute("hidden");
  };

  const clearMechanicPlan = (clearSymptom = true) => {
    if (mechanicPlan) {
      mechanicPlan.innerHTML = "";
      mechanicPlan.setAttribute("hidden", "");
    }
    if (clearSymptom && mechanicSymptom) mechanicSymptom.value = "";
  };

  const trainMechanic = async () => {
    if (!mechanicTrain) return;
    setMechanicError("");
    if (mechanicTrainStatus) setText(mechanicTrainStatus, "loading…");
    busy(mechanicTrain, true, "Loading…");
    try {
      const data = await postJson("/v1/offgrid/mechanic/train", {});
      const added = Number(data.stored || 0);
      const pending = Number(data.pending || 0);
      if (mechanicTrainStatus) {
        setText(
          mechanicTrainStatus,
          added + " new lesson(s); " + pending +
            " pending in Training. Review them before they are used."
        );
      }
    } catch (error) {
      if (mechanicTrainStatus) setText(mechanicTrainStatus, "");
      setMechanicError(error.message || "The mechanic lessons could not be loaded.");
    } finally {
      busy(mechanicTrain, false);
    }
  };

  const runMechanicDiagnosis = async () => {
    const ident = mechanicTarget ? mechanicTarget.value : "";
    if (!ident) {
      setMechanicError("Add or choose an equipment item first.");
      return;
    }
    setMechanicError("");
    clearMechanicPlan(false);
    busy(mechanicDiagnose, true, "Building plan…");
    try {
      const plan = await postJson("/v1/offgrid/mechanic/diagnose", {
        id: ident,
        symptom: mechanicSymptom ? mechanicSymptom.value : "",
      });
      renderMechanicPlan(plan);
    } catch (error) {
      setMechanicError(error.message || "The plan could not be built.");
    } finally {
      busy(mechanicDiagnose, false);
    }
  };

  if (mechanicToggle && mechanicPanel) {
    mechanicToggle.addEventListener("click", () => {
      const opening = mechanicPanel.hasAttribute("hidden");
      if (opening) {
        mechanicPanel.removeAttribute("hidden");
        for (const [button, target] of [
          [toggle, panel],
          [homeToggle, homePanel],
          [modelsToggle, modelsPanel],
          [phoneToggle, phonePanel],
          [trainingToggle, trainingPanel],
        ]) {
          if (target) target.setAttribute("hidden", "");
          if (button) button.setAttribute("aria-expanded", "false");
        }
        loadMechanic();
      } else {
        mechanicPanel.setAttribute("hidden", "");
      }
      mechanicToggle.setAttribute("aria-expanded", String(opening));
    });
  }

  if (document.addEventListener) {
    document.addEventListener("click", (event) => {
      const target = event.target;
      const button = target && target.closest
        ? target.closest("#offgrid-badge .offgrid-actions button")
        : null;
      if (button && button !== mechanicToggle && mechanicPanel) {
        mechanicPanel.setAttribute("hidden", "");
        if (mechanicToggle) mechanicToggle.setAttribute("aria-expanded", "false");
      }
      if (button && button !== guidesToggle && guidesPanel) {
        guidesPanel.setAttribute("hidden", "");
        if (guidesToggle) guidesToggle.setAttribute("aria-expanded", "false");
      }
    }, true);
  }

  if (mechanicList) {
    mechanicList.addEventListener("click", (event) => {
      const target = event.target;
      const removeButton = target && target.closest
        ? target.closest("[data-mechanic-remove]")
        : null;
      if (removeButton) {
        const ident = removeButton.getAttribute("data-mechanic-remove");
        const item = mechanicItems.find((entry) => entry.id === ident);
        if (!item) return;
        if (!window.confirm("Remove " + item.name + " from the saved equipment?")) return;
        setMechanicError("");
        busy(removeButton, true, "Removing…");
        postJson("/v1/offgrid/mechanic/remove", { id: ident })
          .then(() => {
            mechanicRecallStatus.delete(ident);
            clearMechanicPlan();
            return loadMechanic();
          })
          .catch((error) => setMechanicError(error.message || "The item could not be removed."))
          .finally(() => busy(removeButton, false));
        return;
      }
      const diagnoseButton = target && target.closest
        ? target.closest("[data-mechanic-diagnose]")
        : null;
      if (diagnoseButton) {
        if (mechanicTarget) {
          mechanicTarget.value = diagnoseButton.getAttribute("data-mechanic-diagnose");
        }
        clearMechanicPlan();
        if (mechanicSymptom) mechanicSymptom.focus();
      }
    });
  }

  if (mechanicForm) {
    mechanicForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const name = mechanicName ? mechanicName.value.trim() : "";
      if (!name) {
        setMechanicError("Name is required.");
        if (mechanicName) mechanicName.focus();
        return;
      }
      setMechanicError("");
      busy(mechanicAdd, true, "Saving…");
      try {
        const data = await postJson("/v1/offgrid/mechanic/add", {
          name: name,
          kind: mechanicKind ? mechanicKind.value : "other",
          year: mechanicYear ? mechanicYear.value : "",
          make: mechanicMake ? mechanicMake.value : "",
          model: mechanicModel ? mechanicModel.value : "",
          vin: mechanicVin ? mechanicVin.value : "",
          serial: mechanicSerial ? mechanicSerial.value : "",
          manual: mechanicManual ? mechanicManual.value : "",
          notes: mechanicNotes ? mechanicNotes.value : "",
        });
        mechanicForm.reset();
        clearMechanicPlan();
        await loadMechanic();
        if (mechanicTarget && data.equipment && data.equipment.id) {
          mechanicTarget.value = data.equipment.id;
        }
      } catch (error) {
        setMechanicError(error.message || "The equipment could not be saved.");
      } finally {
        busy(mechanicAdd, false);
      }
    });
  }

  if (mechanicDiagnose) {
    mechanicDiagnose.addEventListener("click", runMechanicDiagnosis);
  }

  if (mechanicTrain) {
    mechanicTrain.addEventListener("click", trainMechanic);
  }

  if (mechanicRecall) {
    mechanicRecall.addEventListener("click", () => {
      if (!mechanicOnlineAllowed) {
        showMechanicRecallLinks();
        return;
      }
      showMechanicRecallConsent();
    });
  }

  if (mechanicRecallAgree) {
    mechanicRecallAgree.addEventListener("change", () => {
      if (mechanicRecallSend) {
        mechanicRecallSend.disabled =
          mechanicRecallChecking || !mechanicRecallAgree.checked;
      }
    });
  }

  if (mechanicRecallCancel) {
    mechanicRecallCancel.addEventListener("click", resetMechanicRecall);
  }

  if (mechanicRecallSend) {
    mechanicRecallSend.addEventListener("click", async () => {
      const item = mechanicSelected();
      if (!item) {
        setMechanicError("Add or choose an equipment item first.");
        return;
      }
      if (!mechanicRecallAgree || !mechanicRecallAgree.checked) return;
      if (mechanicRecallChecking) return;
      const requestedId = item.id;
      const attempt = ++mechanicRecallAttempt;
      const stale = () =>
        attempt !== mechanicRecallAttempt ||
        !mechanicTarget ||
        mechanicTarget.value !== requestedId;
      mechanicRecallChecking = true;
      setMechanicError("");
      if (mechanicRecallCancel) mechanicRecallCancel.disabled = true;
      if (mechanicRecall) mechanicRecall.disabled = true;
      busy(mechanicRecallSend, true, "Checking…");
      try {
        const result = await postJson("/v1/offgrid/mechanic/recalls", {
          id: requestedId,
          consent: true,
        });
        if (result.online && result.equipment && result.equipment.id) {
          const changed = mechanicItems.findIndex(
            (item) => item.id === result.equipment.id
          );
          if (changed >= 0) {
            mechanicItems[changed] = Object.assign({}, mechanicItems[changed], {
              last_checked:
                result.equipment.last_checked || result.last_checked || "",
              recheck:
                result.equipment.recheck || mechanicItems[changed].recheck,
            });
            renderMechanicStatus();
          }
        }
        rememberRecallStatus(result, requestedId);
        renderMechanicList();
        updateMechanicPlanBanner(requestedId);
        if (stale()) return;
        mechanicRecallChecking = false;
        if (mechanicRecallAgree) mechanicRecallAgree.checked = false;
        if (mechanicRecallConsent) mechanicRecallConsent.setAttribute("hidden", "");
        renderRecallResult(result);
      } catch (error) {
        if (stale()) return;
        mechanicRecallChecking = false;
        mechanicRecallStatus.set(requestedId, {
          tone: "warn",
          label: "Check failed",
          title: "Recall check did not finish",
          note: "The check did not complete. No result is saved.",
        });
        renderMechanicList();
        updateMechanicPlanBanner(requestedId);
        setMechanicError(error.message || "The recall check could not finish.");
      } finally {
        if (attempt !== mechanicRecallAttempt) return;
        mechanicRecallChecking = false;
        if (mechanicRecallCancel) mechanicRecallCancel.disabled = false;
        if (mechanicRecall) mechanicRecall.disabled = false;
        busy(mechanicRecallSend, false);
        mechanicRecallSend.disabled = !(mechanicRecallAgree && mechanicRecallAgree.checked);
      }
    });
  }

  if (mechanicTarget) {
    mechanicTarget.addEventListener("change", () => {
      clearMechanicPlan();
      resetMechanicRecall();
    });
  }
})();
