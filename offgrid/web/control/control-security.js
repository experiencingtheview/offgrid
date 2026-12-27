/* OffGrid Command Center: security and drones. */
"use strict";

  /* ---------------------------------------------------------------- */
  /* Security and drones                                             */
  /* ---------------------------------------------------------------- */

  const renderSecurity = (data) => {
    const payload = data || {};
    state.securityData = payload;
    const review = payload.status || payload.review || payload;
    const checks = Array.isArray(review.checks) ? review.checks : [];
    const checklist = Array.isArray(payload.checklist) ? payload.checklist : Array.isArray(review.checklist) ? review.checklist : [];
    const events = Array.isArray(payload.events) ? payload.events : Array.isArray(review.events) ? review.events : [];
    const overall = review.overall || (checks.some((item) => item.status === "fail") ? "fail" : checks.some((item) => item.status === "warn") ? "warn" : "ok");
    setText("security-overall", "Local posture: " + String(overall).toUpperCase() + (review.summary ? " · " + review.summary : ""));
    const checksBox = byId("security-checks");
    if (checksBox) {
      clearNode(checksBox);
      if (!checks.length) renderListEmpty(checksBox, "No checks were returned.");
      checks.forEach((item) => {
        checksBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(item.title || item.id || "Check") }),
              make("span", { className: "item-detail", text: [item.detail || "", item.hint ? "Hint: " + item.hint : ""].filter(Boolean).join(" · ") })
            ]),
            make("span", { className: "badge " + String(item.status || "info"), text: String(item.status || "info") })
          ])
        );
      });
    }
    const checklistBox = byId("security-checklist");
    if (checklistBox) {
      clearNode(checklistBox);
      if (!checklist.length) checklistBox.appendChild(make("li", { text: "No action items." }));
      checklist.forEach((item) => {
        const label = typeof item === "string" ? item : [item.done ? "Done:" : "To do:", item.title || item.label || item.text || ""][0] + " " + (item.detail || "");
        checklistBox.appendChild(make("li", { text: String(label).trim() }));
      });
    }
    const eventsBox = byId("security-events");
    if (eventsBox) {
      clearNode(eventsBox);
      if (!events.length) eventsBox.appendChild(make("li", { text: "No incident notes yet." }));
      events.forEach((event) => {
        const id = event.id || "";
        const line = make("li", {}, [
          "[" + String(event.severity || "info").toUpperCase() + "] " + String(event.title || event.kind || "Event") +
            (event.detail ? " — " + String(event.detail) : "") +
            (event.created_at || event.at ? " · " + formatTime(event.created_at || event.at) : "") +
            (event.acknowledged ? " · acknowledged" : "")
        ]);
        if (id && !event.acknowledged) {
          line.appendChild(make("button", {
            type: "button",
            className: "button small secondary list-action",
            text: "Acknowledge",
            on: { click: () => acknowledgeSecurity(id) }
          }));
        }
        eventsBox.appendChild(line);
      });
    }
    renderSecurityAutofix(payload);
    renderSecurityFixHistory(payload);
    renderSecurityActions(payload);
  };

  const securityHasIssues = (review) => {
    if (!review || typeof review !== "object") return false;
    const checks = Array.isArray(review.checks) ? review.checks : [];
    const counts = review.counts && typeof review.counts === "object" ? review.counts : {};
    const findingsTotal = Number(review.findings_total !== undefined ? review.findings_total : Array.isArray(review.findings) ? review.findings.length : 0) || 0;
    const overall = String(review.overall || "").toLowerCase();
    return (
      overall === "warn" ||
      overall === "fail" ||
      Number(counts.warn || 0) + Number(counts.fail || 0) > 0 ||
      checks.some((item) => ["warn", "fail"].includes(String((item && item.status) || "").toLowerCase())) ||
      findingsTotal > 0
    );
  };

  const renderSecurityFixResult = (report) => {
    const box = byId("security-ai-fix-result");
    if (!box) return;
    clearNode(box);
    if (!report || typeof report !== "object" || !report.id) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    box.appendChild(make("strong", { text: String(report.message || "AI security fix run") }));
    if (report.recheck_failed) box.appendChild(make("p", { className: "error", text: String(report.recheck_note || "The recheck after safe fixes failed. Results may be stale.") }));
    if (report.summary) box.appendChild(make("p", { text: String(report.summary) }));
    const modeParts = [];
    if (report.ai_used) modeParts.push("Local AI used for this run.");
    if (report.ai_note) modeParts.push(String(report.ai_note));
    const modeLine = modeParts.join(" ") || "Safe fixes ran without the local model.";
    if (modeLine) box.appendChild(make("p", { className: "muted small", text: modeLine }));
    const steps = Array.isArray(report.steps) ? report.steps : [];
    if (steps.length) {
      const list = make("ul", { className: "action-steps" });
      steps.slice(0, 8).forEach((step) => {
        const mark = step.ok ? "✓ " : "✗ ";
        const undo = step.undoable ? " · can be undone in Guided security actions" : "";
        list.appendChild(make("li", { text: mark + String(step.title || step.action || "Action") + (step.detail ? ": " + String(step.detail) : "") + undo }));
      });
      box.appendChild(list);
    }
    const manual = Array.isArray(report.manual_steps) ? report.manual_steps : [];
    if (manual.length) {
      box.appendChild(make("strong", { text: "Next steps" }));
      const list = make("ol", { className: "action-steps" });
      manual.slice(0, 8).forEach((step) => list.appendChild(make("li", { text: String(step) })));
      box.appendChild(list);
    }
    if (report.finished_at) box.appendChild(make("p", { className: "muted small", text: "Finished " + formatTime(report.finished_at) + (report.stored === false ? " · report not saved" : "") }));
  };

  const renderSecurityAutofix = (payload) => {
    const box = byId("security-ai-fix-box");
    if (!box) return;
    const review = payload.status || payload.review || payload;
    const hasIssues = payload.has_issues !== undefined ? Boolean(payload.has_issues) : securityHasIssues(review);
    const report = payload.autofix && typeof payload.autofix === "object" ? payload.autofix : null;
    const hasReport = Boolean(report && report.id);
    box.hidden = !hasIssues && !hasReport;
    const button = byId("security-ai-fix");
    if (button) {
      button.hidden = !hasIssues;
      button.disabled = !hasIssues;
    }
    const note = byId("security-ai-fix-note");
    if (note) {
      if (hasIssues) {
        note.textContent = hasReport
          ? "Last run: " + String(report.finished_at ? formatTime(report.finished_at) : "saved") + (report.ai_used ? " · local AI used" : " · safe fixes only") + ". Press Start AI fix to run again."
          : "Issues found. Press Start AI fix. The AI will work through safe fixes on its own. Reversible changes can be undone.";
      } else {
        note.textContent = hasReport ? "No open security issues. The last run is shown below." : "";
      }
    }
    renderSecurityFixResult(report);
  };

  const securityActionButton = (label, handler, kind) => make("button", {
    type: "button",
    className: "button small " + (kind || "secondary"),
    text: label,
    on: { click: handler }
  });

  const renderSecurityFixHistory = (payload) => {
    const wrap = byId("security-ai-fix-history-wrap");
    const box = byId("security-ai-fix-history");
    if (!wrap || !box) return;
    clearNode(box);
    const runs = Array.isArray(payload && payload.autofix_history) ? payload.autofix_history : [];
    wrap.hidden = !runs.length;
    if (!runs.length) return;
    const pending = new Set(
      (Array.isArray(payload && payload.pending_undos) ? payload.pending_undos : [])
        .filter((item) => !(item && (item.damaged || item.action === "damaged")))
        .map((item) => String((item && (item.undo_id || item.id)) || ""))
        .filter(Boolean)
    );
    runs.slice(0, 10).forEach((run) => {
      const entry = run && typeof run === "object" ? run : {};
      const steps = Array.isArray(entry.steps) ? entry.steps : [];
      const stepText = steps
        .slice(0, 8)
        .map((step) => (step.ok ? "OK " : "FAILED ") + String(step.title || step.action || "Action"))
        .join(" · ");
      const main = make("div", { className: "item-main" }, [
        make("strong", {
          text: [String(entry.message || entry.status || "Security fix run"), entry.finished_at ? formatTime(entry.finished_at) : ""].filter(Boolean).join(" · ")
        }),
        entry.summary ? make("span", { className: "item-detail", text: String(entry.summary) }) : null,
        stepText ? make("span", { className: "item-detail", text: stepText }) : null
      ]);
      const actions = make("div", { className: "item-actions" });
      steps.slice(0, 8).forEach((step) => {
        const undoId = String(step.undo_id || "");
        if (step.undoable && undoId && pending.has(undoId)) {
          actions.appendChild(
            securityActionButton("Undo", () => undoSecurityAction(undoId, { action: step.action, summary: step.title || step.action || "Security fix" }), "secondary")
          );
        }
      });
      const item = make("div", { className: "list-item" }, [main]);
      if (actions.childNodes.length) item.appendChild(actions);
      box.appendChild(item);
    });
  };

  const renderSecurityActions = (payload) => {
    const actionsBox = byId("security-actions");
    setText("security-actions-note", String((payload && payload.actions_error) || ""));
    if (actionsBox) {
      clearNode(actionsBox);
      const actions = Array.isArray(payload && payload.actions) ? payload.actions : [];
      if (!actions.length) actionsBox.appendChild(make("p", { className: "empty-note", text: "No guided security actions were returned." }));
      actions.forEach((action) => {
        const id = String(action.id || "");
        const title = String(action.title || id || "Security action");
        const why = String(action.why || "");
        const summary = String(action.summary || "");
        const reason = String(action.reason || "");
        const hint = String(action.hint || "");
        const available = Boolean(action.available) && action.apply_supported !== false;
        const details = [summary, reason, hint].filter(Boolean);
        const main = make("div", { className: "item-main" }, [
          make("strong", { text: title }),
          why ? make("p", { className: "action-detail", text: why }) : null,
          details.length ? make("p", { className: "action-detail", text: details.join(" · ") }) : null
        ]);
        if (Array.isArray(action.changes) && action.changes.length) {
          main.appendChild(make("p", { className: "action-detail", text: "Before → after permission details" }));
          const list = make("ul", { className: "action-steps" });
          action.changes.slice(0, 6).forEach((change) => {
            list.appendChild(make("li", { text: String(change.path || "path") + ": before " + String(change.from || "?") + " → after " + String(change.to || "?") }));
          });
          main.appendChild(list);
        }
        if (Array.isArray(action.steps) && action.steps.length) {
          const list = make("ol", { className: "action-steps" });
          action.steps.slice(0, 8).forEach((step) => list.appendChild(make("li", { text: String(step) })));
          main.appendChild(list);
        }
        const row = make("div", { className: "item-actions" });
        if (id === "revoke_paired_device" && available) {
          const targets = Array.isArray(action.targets) ? action.targets : [];
          if (targets.length) {
            const targetWrap = make("div", { className: "mini-actions" });
            targets.slice(0, 8).forEach((target) => {
              const label = String(target.label || target.id || "Device");
              targetWrap.appendChild(make("div", { className: "target-row" }, [
                make("span", { text: label + " · " + String(target.id || "") + (target.stale ? " · not seen recently" : "") }),
                securityActionButton("Revoke", () => applySecurityAction(id, { device_id: String(target.id || "") }, "Revoke paired device “" + label + "”?"), "danger")
              ]));
            });
            main.appendChild(targetWrap);
          }
          const staleIds = Array.isArray(action.stale_ids) ? action.stale_ids : [];
          if (staleIds.length) row.appendChild(securityActionButton("Revoke " + staleIds.length + " stale device(s)", () => applySecurityAction(id, { stale: true }, "Revoke " + staleIds.length + " stale paired device(s)?"), "danger"));
          if (targets.length) row.appendChild(securityActionButton("Revoke all paired devices", () => applySecurityAction(id, { all: true }, "Revoke every paired hub device? Every device will need a new pairing code."), "danger"));
        } else if (id === "tighten_permissions" && available) {
          row.appendChild(securityActionButton("Tighten permissions", () => applySecurityAction(id, null, "Change private OffGrid file permissions to owner-only?")));
        } else if (id === "redact_workspace_secrets" && available) {
          row.appendChild(securityActionButton("Redact secrets", () => applySecurityAction(id, null, "Replace detected secret values in workspace files with a placeholder? Rotate any value that was already exposed. This keeps a private undo copy of the original file text under .offgrid/command-center/security-undos until undo or cleanup. Undo restores the files."), "danger"));
        } else if (id === "rotate_studio_access_key" && available) {
          row.appendChild(securityActionButton("Rotate Studio key", () => applySecurityAction(id, null, "Rotate the local Studio access key?\n\nThis replaces .offgrid/studio-key with a new random key. Browser sessions end after Studio restarts. Paired hub devices stay paired. The old key is kept in a private undo snapshot until undo or discard. Restart Studio and read the new key from .offgrid/studio-key."), "danger"));
        } else if (id === "rotate_hub_access_key" && available) {
          row.appendChild(securityActionButton("Rotate hub access", () => applySecurityAction(id, null, "Rotate local hub access?\n\nThis signs out every paired hub device and clears every pending pairing code. Every device must pair again with a new code. It does not change the Studio access key file."), "danger"));
        } else if (available) {
          row.appendChild(securityActionButton(id === "verify_runtime" ? "Verify files" : "Apply", () => applySecurityAction(id, null, "Apply: " + title + "?")));
        }
        const card = make("article", { className: "list-item", dataset: { actionId: id } }, [main]);
        if (row.childNodes.length) card.appendChild(row);
        actionsBox.appendChild(card);
      });
    }
    const undoBox = byId("security-undos");
    if (undoBox) {
      clearNode(undoBox);
      const undos = Array.isArray(payload && payload.pending_undos) ? payload.pending_undos : [];
      if (!undos.length) undoBox.appendChild(make("p", { className: "empty-note", text: "No security actions can be undone right now." }));
      undos.forEach((entry) => {
        const undoId = String(entry.undo_id || entry.id || "");
        const damaged = Boolean(entry.damaged) || String(entry.action || "") === "damaged";
        undoBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(entry.action || "Security action") }),
              make("span", { className: "item-detail", text: [String(entry.summary || ""), entry.created_at ? formatTime(entry.created_at) : ""].filter(Boolean).join(" · ") })
            ]),
            make("div", { className: "item-actions" }, [
              !damaged && undoId ? securityActionButton("Undo", () => undoSecurityAction(undoId, entry), "secondary") : null,
              undoId ? securityActionButton("Discard copy", () => discardSecurityUndo(undoId, entry), "secondary") : null
            ])
          ])
        );
      });
    }
    const logBox = byId("security-action-log");
    if (logBox) {
      clearNode(logBox);
      const log = Array.isArray(payload && payload.action_log) ? payload.action_log : [];
      if (!log.length) logBox.appendChild(make("li", { text: "No security actions recorded yet." }));
      log.slice(-10).forEach((entry) => {
        logBox.appendChild(make("li", { text: [entry.at ? formatTime(entry.at) : "", String(entry.event || "event"), String(entry.action || ""), entry.ok ? "ok" : "failed", String(entry.summary || "")].filter(Boolean).join(" · ") }));
      });
    }
  };

  const exportSecurityReport = () => {
    const payload = state.securityData || {};
    const review = payload.status || payload.review || payload;
    const checks = Array.isArray(review.checks) ? review.checks : [];
    const checklist = Array.isArray(payload.checklist) ? payload.checklist : [];
    const lines = ["# OffGrid security report", "", "Generated: " + formatTime(new Date()), "", "Local posture: " + String(review.overall || "unknown").toUpperCase()];
    if (review.summary) lines.push(String(review.summary));
    lines.push("", "Local checks only. Nothing was uploaded or sent to the network.", "", "## Checks", "");
    if (!checks.length) lines.push("- No checks were returned.");
    checks.forEach((item) => lines.push("- [" + String(item.status || "info").toUpperCase() + "] " + String(item.title || item.id || "Check") + (item.detail ? " — " + String(item.detail) : "")));
    lines.push("", "## Action checklist", "");
    if (!checklist.length) lines.push("- No action items.");
    checklist.forEach((item) => lines.push("- " + (typeof item === "string" ? item : String(item.text || item.title || item.label || ""))));
    lines.push("", "## Guided actions before and after", "");
    const actions = Array.isArray(payload.actions) ? payload.actions : [];
    let changeLines = 0;
    actions.forEach((action) => {
      const changes = Array.isArray(action.changes) ? action.changes : [];
      changes.forEach((change) => {
        lines.push("- " + String(action.title || action.id || "Action") + " · " + String(change.path || "path") + ": before " + String(change.from || "?") + " → after " + String(change.to || "?"));
        changeLines += 1;
      });
    });
    if (!changeLines) lines.push("- No guided permission changes were listed.");
    const autofix = payload.autofix && typeof payload.autofix === "object" ? payload.autofix : {};
    if (autofix.id) {
      lines.push("", "## Latest AI security fix run", "");
      lines.push("- Result: " + String(autofix.message || autofix.status || "finished"));
      if (autofix.summary) lines.push("- Summary: " + String(autofix.summary));
      lines.push("- Mode: " + (autofix.ai_used ? "local AI used" : String(autofix.ai_note || "safe fixes only")));
      if (autofix.recheck_failed) lines.push("- Recheck: " + String(autofix.recheck_note || "failed; results may be stale"));
      const fixSteps = Array.isArray(autofix.steps) ? autofix.steps : [];
      fixSteps.forEach((step) => lines.push("- " + (step.ok ? "OK" : "FAILED") + " " + String(step.title || step.action || "Action") + (step.detail ? ": " + String(step.detail) : "")));
      const manualSteps = Array.isArray(autofix.manual_steps) ? autofix.manual_steps : [];
      manualSteps.forEach((step) => lines.push("- Next: " + String(step)));
    }
    const history = Array.isArray(payload.autofix_history) ? payload.autofix_history : [];
    lines.push("", "## Past AI security fix runs", "");
    if (!history.length) lines.push("- No saved fix runs yet.");
    history.slice(0, 10).forEach((run) => {
      if (!run || typeof run !== "object") return;
      lines.push("- " + [run.finished_at ? formatTime(run.finished_at) : "", String(run.message || run.status || "Security fix run"), run.summary ? String(run.summary) : ""].filter(Boolean).join(" · "));
      (Array.isArray(run.steps) ? run.steps : []).forEach((step) => lines.push("  - " + (step.ok ? "OK" : "FAILED") + " " + String(step.title || step.action || "Action") + (step.undo_id ? " (undo id " + String(step.undo_id) + ")" : "")));
    });
    lines.push("", "## Pending undos", "");
    const undos = Array.isArray(payload.pending_undos) ? payload.pending_undos : [];
    if (!undos.length) lines.push("- None.");
    undos.forEach((entry) => lines.push("- " + String(entry.action || "Action") + (entry.summary ? ": " + String(entry.summary) : "") + (entry.created_at ? " · " + formatTime(entry.created_at) : "")));
    lines.push("", "## Action log", "");
    const log = Array.isArray(payload.action_log) ? payload.action_log : [];
    if (!log.length) lines.push("- No security actions recorded yet.");
    log.slice(-20).forEach((entry) => lines.push("- " + [entry.at ? formatTime(entry.at) : "", String(entry.event || "event"), String(entry.action || ""), entry.ok ? "ok" : "failed", String(entry.summary || "")].filter(Boolean).join(" · ")));
    lines.push("", "This report is a local self-check, not a guarantee of safety.", "");
    if (downloadTextFile("offgrid-security-report-" + dateStamp() + ".md", lines.join("\n"), "text/markdown")) {
      toast("Security report exported.");
    }
  };

  const securityAutofixActions = () => {
    const payload = state.securityData || {};
    const actions = Array.isArray(payload.autofix_actions) ? payload.autofix_actions : [];
    return actions
      .map((item) => (typeof item === "string" ? item : item && item.id ? String(item.id) : ""))
      .filter(Boolean);
  };

  const securityAutofixConfirmText = () => {
    const payload = state.securityData || {};
    const actions = Array.isArray(payload.autofix_actions) ? payload.autofix_actions : [];
    const parts = actions
      .map((item) => (typeof item === "string" ? item : String((item && (item.label || item.id)) || "")))
      .filter(Boolean);
    let message = "Start the local AI on fixing security issues? It will review the checks and work on safe fixes on its own.";
    if (parts.length) message += " It can apply these safe actions: " + parts.join("; ") + ".";
    message += " Reversible changes can be undone.";
    return message;
  };

  let securityLoadSeq = 0;

  const runSecurityAutofix = async () => {
    if (!window.confirm(securityAutofixConfirmText())) return;
    const requestToken = ++securityLoadSeq;
    const button = byId("security-ai-fix");
    setError("security-ai-fix-error", "");
    setError("security-error", "");
    setBusy(button, true, "AI fixing…", "Start AI fix");
    setText("security-ai-fix-note", "Local AI is reviewing issues and applying safe fixes…");
    try {
      const data = await request("/api/security/autofix", { method: "POST", body: { confirm: true, actions: securityAutofixActions() }, timeout: 300000 });
      toast(String(data.message || "AI security fix run finished."));
      try {
        const fresh = await request("/api/security", { timeout: 60000 });
        if (requestToken !== securityLoadSeq) return;
        const payload = fresh && typeof fresh === "object" ? fresh : Object.assign({}, state.securityData || {});
        if (data && data.stored === false) payload.autofix = data;
        renderSecurity(payload);
      } catch (loadError) {
        if (requestToken !== securityLoadSeq) return;
        const payload = Object.assign({}, state.securityData || {}, { autofix: data });
        renderSecurity(payload);
        setError("security-error", friendlyApiError(loadError, "Security checks could not reload, but the AI fix run finished."));
      }
    } catch (error) {
      setText("security-ai-fix-note", "");
      setError("security-ai-fix-error", friendlyApiError(error, "The AI security fix could not start."));
    } finally {
      const current = byId("security-ai-fix");
      if (current) {
        current.textContent = "Start AI fix";
        current.disabled = Boolean(current.hidden);
      }
    }
  };

  const applySecurityAction = async (actionId, options, confirmText) => {
    if (!window.confirm(confirmText || "Apply this security action?")) return;
    setError("security-error", "");
    setText("security-actions-note", "Applying security action…");
    const body = { action_id: actionId, confirm: true };
    if (options && typeof options === "object") body.options = options;
    try {
      const data = await request("/api/security/actions/apply", { method: "POST", body, timeout: 60000 });
      toast(String(data.detail || "Security action applied."));
      await loadSecurity();
    } catch (error) {
      setText("security-actions-note", "");
      setError("security-error", friendlyApiError(error, "The security action could not be applied."));
    }
  };

  const undoSecurityAction = async (undoId, entry) => {
    if (!undoId) return;
    if (!window.confirm("Undo this security action? " + String((entry && entry.summary) || undoId))) return;
    setError("security-error", "");
    try {
      const data = await request("/api/security/actions/undo", { method: "POST", body: { undo_id: undoId, confirm: true }, timeout: 60000 });
      toast(String(data.detail || "Security action undone."));
      await loadSecurity();
    } catch (error) {
      setError("security-error", friendlyApiError(error, "The security action could not be undone."));
    }
  };

  const discardSecurityUndo = async (undoId, entry) => {
    if (!undoId) return;
    const summary = String((entry && entry.summary) || "");
    if (!window.confirm("Discard this undo copy? The saved copy is deleted and cannot be restored. Workspace files and settings are not changed." + (summary ? " " + summary : ""))) return;
    setError("security-error", "");
    try {
      const data = await request("/api/security/actions/discard", { method: "POST", body: { undo_id: undoId, confirm: true }, timeout: 60000 });
      toast(String(data.detail || "Undo copy discarded."));
      await loadSecurity();
    } catch (error) {
      setError("security-error", friendlyApiError(error, "The undo copy could not be discarded."));
    }
  };

  const clearSecurityFixHistory = async () => {
    if (!window.confirm("Clear the saved fix run history? Past run summaries will be removed. The latest fix report stays.")) return;
    const button = byId("security-ai-fix-history-clear");
    setError("security-error", "");
    setBusy(button, true, "Clearing…", "Clear history");
    try {
      const data = await request("/api/security/autofix/history/clear", { method: "POST", body: { confirm: true }, timeout: 60000 });
      toast(String(data.detail || "Fix run history cleared."));
      await loadSecurity();
    } catch (error) {
      setError("security-error", friendlyApiError(error, "The fix history could not be cleared."));
    } finally {
      setBusy(button, false, "Clearing…", "Clear history");
    }
  };

  const runSafetyEval = async () => {
    const button = byId("security-run-safety-eval");
    const box = byId("security-safety-result");
    setError("security-error", "");
    setBusy(button, true, "Running…", "Run safety checks");
    try {
      const data = await request("/api/security/safety-eval", { method: "POST", body: {}, timeout: 120000 });
      if (box) {
        clearNode(box);
        box.hidden = false;
        const passed = Number(data.passed || 0);
        const total = Number(data.total || 0);
        box.appendChild(make("strong", { text: "Safety checks: " + passed + " of " + total + " passed" }));
        const cases = Array.isArray(data.cases) ? data.cases : [];
        const failed = cases.filter((item) => {
          if (!item) return false;
          if (item.passed === true || item.ok === true) return false;
          const status = String(item.status || "").toLowerCase();
          return !(status === "pass" || status === "passed" || status === "ok");
        });
        if (failed.length) {
          const list = make("ul");
          failed.slice(0, 8).forEach((item) => list.appendChild(make("li", { text: String(item.title || item.id || "Case") + (item.detail ? ": " + String(item.detail) : "") })));
          box.appendChild(list);
        } else {
          box.appendChild(make("p", { text: "No failed cases. These are offline checks, not a guarantee of safety." }));
        }
        if (data.disclaimer) box.appendChild(make("p", { className: "muted small", text: String(data.disclaimer) }));
      }
      toast(data.ok ? "Safety checks passed." : "Safety checks found issues.");
    } catch (error) {
      setError("security-error", friendlyApiError(error, "Safety checks could not run."));
    } finally {
      setBusy(button, false, "Running…", "Run safety checks");
    }
  };

  const loadSecurity = async () => {
    const requestToken = ++securityLoadSeq;
    setError("security-error", "");
    setError("security-ai-fix-error", "");
    let data;
    try {
      data = await request("/api/security", { timeout: 60000 });
    } catch (error) {
      if (requestToken !== securityLoadSeq) return;
      throw error;
    }
    if (requestToken !== securityLoadSeq) return;
    renderSecurity(data);
  };

  const acknowledgeSecurity = async (id) => {
    setError("security-error", "");
    try {
      await request("/api/security/ack", { method: "POST", body: id ? { id } : {} });
      await loadSecurity();
    } catch (error) {
      setError("security-error", friendlyApiError(error, "The event could not be acknowledged."));
    }
  };

  const renderDrones = (data) => {
    const payload = data || {};
    state.drones = payload;
    const drones = Array.isArray(payload.drones) ? payload.drones : [];
    const missions = Array.isArray(payload.missions) ? payload.missions : [];
    const log = Array.isArray(payload.log) ? payload.log : Array.isArray(payload.mission_log) ? payload.mission_log : [];
    const telemetryMap = payload.telemetry && typeof payload.telemetry === "object" ? payload.telemetry : {};
    const list = byId("drones-list");
    if (list) {
      clearNode(list);
      if (!drones.length) renderListEmpty(list, "No drones yet. Add a simulator drone to plan a practice mission.");
      drones.forEach((drone) => {
        const id = String(drone.id || "");
        const telemetry = (drone.telemetry && typeof drone.telemetry === "object" ? drone.telemetry : telemetryMap[id]) || null;
        const detailParts = [drone.kind || "simulator", drone.endpoint || "local simulator", drone.serial ? "serial " + drone.serial : ""];
        if (drone.capabilities && drone.capabilities.speaker) detailParts.push("speaker");
        if (drone.capabilities && drone.capabilities.microphone) detailParts.push("microphone");
        if (drone.agent && drone.agent.name) detailParts.push("agent " + String(drone.agent.name));
        const droneSenses = Array.isArray(drone.attachments) ? drone.attachments : [];
        if (droneSenses.length) detailParts.push(droneSenses.length + (droneSenses.length === 1 ? " sense" : " senses"));
        if (telemetry) {
          detailParts.push(
            "battery " + (telemetry.battery_percent !== undefined ? telemetry.battery_percent + "%" : "?") +
            " · GPS " + (telemetry.gps_satellites !== undefined ? telemetry.gps_satellites : "?") +
            " · link " + (telemetry.link_ok === false ? "down" : "ok")
          );
        }
        list.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(drone.name || drone.id || "Drone") }),
              make("span", { className: "item-detail", text: detailParts.filter(Boolean).join(" · ") })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", {
                type: "button",
                className: "button small secondary",
                text: "Telemetry",
                on: { click: () => checkDroneTelemetry(id) }
              }),
              make("button", {
                type: "button",
                className: "button small danger",
                text: "Remove",
                on: { click: () => removeDrone(id, drone) }
              })
            ])
          ])
        );
      });
    }
    const select = byId("mission-drone");
    if (select) {
      const current = select.value;
      clearNode(select);
      drones.forEach((drone) => {
        select.appendChild(make("option", { value: String(drone.id || ""), text: String(drone.name || drone.id || "Drone") }));
      });
      if (current && drones.some((drone) => String(drone.id) === current)) select.value = current;
    }
    renderAgentPanel(drones, payload);
    const missionsBox = byId("drones-missions");
    if (missionsBox) {
      clearNode(missionsBox);
      if (!missions.length) renderListEmpty(missionsBox, "No missions planned yet.");
      missions.slice().reverse().forEach((mission) => {
        const id = String(mission.id || mission.mission_id || "");
        const summary = [
          "drone " + (mission.drone_id || "?"),
          mission.distance_m !== undefined ? formatNumber(mission.distance_m, 0) + " m" : "",
          mission.estimated_seconds !== undefined ? formatNumber(mission.estimated_seconds, 0) + " s" : "",
          mission.battery_estimate_percent !== undefined ? "battery est. " + formatNumber(mission.battery_estimate_percent, 0) + "%" : "",
          mission.source === "ai" ? "AI planned" : "",
          mission.status || "planned"
        ].filter(Boolean).join(" · ");
        missionsBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(mission.purpose || "Mission") + " · " + id }),
              make("span", { className: "item-detail", text: summary })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", {
                type: "button",
                className: "button small secondary",
                text: "Preflight",
                on: { click: () => preflightMission(id) }
              }),
              make("button", {
                type: "button",
                className: "button small secondary",
                text: "Simulate",
                on: { click: () => executeMission(id, false) }
              }),
              make("button", {
                type: "button",
                className: "button small primary",
                text: "AI auto-fly",
                on: { click: (event) => autoFlyMission(id, event && event.currentTarget) }
              })
            ])
          ])
        );
      });
    }
    const logBox = byId("drones-log");
    if (logBox) {
      clearNode(logBox);
      if (!log.length) logBox.appendChild(make("li", { text: "No drone activity yet." }));
      log.slice(0, 20).forEach((entry) => {
        const line = typeof entry === "string" ? entry : [entry.at || entry.time ? formatTime(entry.at || entry.time) : "", entry.kind || entry.event || "", entry.detail || entry.message || entry.mission_id || ""].filter(Boolean).join(" · ");
        logBox.appendChild(make("li", { text: String(line) }));
      });
    }
  };

  const loadDrones = async () => {
    setError("drone-add-error", "");
    const data = await request("/api/drones", { timeout: 60000 });
    renderDrones(data);
  };

  const telemetryAgeLabel = (stamp) => {
    if (!stamp) return "age unknown";
    const date = new Date(typeof stamp === "number" ? stamp * 1000 : stamp);
    if (Number.isNaN(date.getTime())) return "age unknown";
    const seconds = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));
    if (seconds < 60) return "age " + seconds + " s";
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return "age " + minutes + " min" + (minutes >= 5 ? " (stale)" : "");
    const hours = Math.floor(minutes / 60);
    if (hours < 48) return "age " + hours + " h (stale)";
    return "age " + Math.floor(hours / 24) + " days (stale)";
  };

  const showTelemetryAge = (data) => {
    const stamp = data && (data.read_at || data.readAt || data.fetched_at || data.at);
    setText("drone-telemetry-age", stamp ? "Snapshot read at " + formatTime(stamp) + " · " + telemetryAgeLabel(stamp) + ". Preflight uses your reviewed values." : "");
  };

  const exportDroneReport = () => {
    const payload = state.drones || {};
    const drones = Array.isArray(payload.drones) ? payload.drones : [];
    const missions = Array.isArray(payload.missions) ? payload.missions : [];
    const log = Array.isArray(payload.log) ? payload.log : Array.isArray(payload.mission_log) ? payload.mission_log : [];
    const lines = [
      "# OffGrid drone mission report",
      "",
      "Generated: " + formatTime(new Date()),
      "",
      "Read-only notice: this page only reads telemetry and plans or simulates missions. It never sends arm, takeoff, mission upload or other flight commands.",
      "",
      "## Drones",
      ""
    ];
    if (!drones.length) lines.push("- No drones saved.");
    drones.forEach((drone) => {
      lines.push("- " + String(drone.name || drone.id || "Drone") + " · " + String(drone.kind || "simulator") + (drone.serial ? " · serial " + String(drone.serial) : "") + (drone.endpoint ? " · endpoint " + String(drone.endpoint) : ""));
    });
    lines.push("", "## Missions", "");
    if (!missions.length) lines.push("- No missions planned.");
    missions.forEach((mission) => {
      lines.push(
        "- " + String(mission.purpose || "Mission") + " · " + String(mission.id || mission.mission_id || "") +
        (mission.drone_id ? " · drone " + String(mission.drone_id) : "") +
        (mission.status ? " · " + String(mission.status) : "") +
        (mission.distance_m !== undefined ? " · " + formatNumber(mission.distance_m, 0) + " m" : "") +
        (mission.estimated_seconds !== undefined ? " · " + formatNumber(mission.estimated_seconds, 0) + " s" : "") +
        (mission.battery_estimate_percent !== undefined ? " · battery est. " + formatNumber(mission.battery_estimate_percent, 0) + "%" : "")
      );
    });
    lines.push("", "## Latest read-only telemetry snapshot", "");
    const telemetryData = state.droneTelemetry;
    if (!telemetryData) {
      lines.push("- No live telemetry has been read in this session.");
    } else {
      const inputs = telemetryData.preflight_inputs && typeof telemetryData.preflight_inputs === "object" ? telemetryData.preflight_inputs : {};
      const stamp = telemetryData.read_at || telemetryData.fetched_at || "";
      if (stamp) lines.push("- Read at: " + formatTime(stamp) + " (" + telemetryAgeLabel(stamp) + ")");
      lines.push("- Battery: " + (inputs.battery_percent !== undefined ? formatNumber(inputs.battery_percent, 1) + "%" : "?") + " · GPS: " + (inputs.gps_satellites !== undefined ? String(inputs.gps_satellites) : "?") + " · Link: " + (inputs.link_ok === false ? "down" : inputs.link_ok === true ? "up" : "?") + " · Home: " + (inputs.home_set === false ? "not set" : inputs.home_set === true ? "set" : "?"));
      const warnings = Array.isArray(telemetryData.warnings) ? telemetryData.warnings : [];
      warnings.forEach((warning) => lines.push("- Warning: " + String(warning)));
    }
    lines.push("", "## Recent activity", "");
    if (!log.length) lines.push("- No drone activity yet.");
    log.slice(0, 20).forEach((entry) => {
      const line = typeof entry === "string" ? entry : [entry.at || entry.time ? formatTime(entry.at || entry.time) : "", entry.kind || entry.event || "", entry.detail || entry.message || entry.mission_id || ""].filter(Boolean).join(" · ");
      lines.push("- " + String(line));
    });
    lines.push("", "Simulation and planning only. Keep a person ready whenever real hardware is used.", "");
    if (downloadTextFile("offgrid-drone-report-" + dateStamp() + ".md", lines.join("\n"), "text/markdown")) {
      toast("Drone mission report exported.");
    }
  };

  const clearDroneTelemetry = () => {
    state.droneTelemetry = null;
    setText("drone-telemetry-age", "");
    ["drone-preflight-battery", "drone-preflight-gps", "drone-preflight-altitude", "drone-preflight-distance"].forEach((id) => {
      const node = byId(id);
      if (node) node.value = "";
    });
    if (byId("drone-preflight-link")) byId("drone-preflight-link").checked = false;
    if (byId("drone-preflight-home")) byId("drone-preflight-home").checked = false;
    const inputs = byId("drone-preflight-inputs");
    if (inputs) inputs.hidden = true;
    const box = byId("drone-telemetry-result");
    if (box) {
      clearNode(box);
      box.hidden = true;
    }
  };

  const readDroneTelemetry = async (event) => {
    event.preventDefault();
    setError("drone-telemetry-error", "");
    clearDroneTelemetry();
    setText("drone-telemetry-note", "Reading a read-only snapshot…");
    const url = byId("drone-telemetry-url") ? byId("drone-telemetry-url").value.trim() : "";
    if (!url) {
      setText("drone-telemetry-note", "");
      setError("drone-telemetry-error", "Enter a private-LAN telemetry address first.");
      return;
    }
    const form = byId("drone-telemetry-read-form");
    const button = form ? form.querySelector("button[type=submit]") : null;
    setBusy(button, true, "Reading…", "Read live telemetry (read-only)");
    try {
      const data = await request("/api/drones/telemetry/read", { method: "POST", body: { url }, timeout: 30000 });
      if (data && typeof data === "object" && !data.read_at) data.read_at = new Date().toISOString();
      state.droneTelemetry = data;
      showTelemetryAge(data);
      const inputs = data.preflight_inputs && typeof data.preflight_inputs === "object" ? data.preflight_inputs : {};
      const inputMap = [
        ["drone-preflight-battery", inputs.battery_percent],
        ["drone-preflight-gps", inputs.gps_satellites],
        ["drone-preflight-altitude", inputs.altitude_m],
        ["drone-preflight-distance", inputs.distance_m]
      ];
      inputMap.forEach(([id, value]) => {
        const node = byId(id);
        if (node) node.value = value === undefined || value === null ? "" : String(value);
      });
      if (byId("drone-preflight-link")) byId("drone-preflight-link").checked = Boolean(inputs.link_ok);
      if (byId("drone-preflight-home")) byId("drone-preflight-home").checked = Boolean(inputs.home_set);
      if (byId("drone-preflight-inputs")) byId("drone-preflight-inputs").hidden = false;
      const box = byId("drone-telemetry-result");
      if (box) {
        clearNode(box);
        box.hidden = false;
        const telemetry = data.telemetry && typeof data.telemetry === "object" ? data.telemetry : {};
        box.appendChild(make("strong", { text: "Read-only telemetry snapshot" }));
        const summary = [
          "Battery " + (inputs.battery_percent !== undefined ? formatNumber(inputs.battery_percent, 1) + "%" : "?"),
          "GPS " + (inputs.gps_satellites !== undefined ? String(inputs.gps_satellites) : "?"),
          "Link " + (inputs.link_ok === false ? "down" : inputs.link_ok === true ? "up" : "?"),
          "Home " + (inputs.home_set === false ? "not set" : inputs.home_set === true ? "set" : "?")
        ];
        box.appendChild(make("p", { text: summary.join(" · ") }));
        if (telemetry.source) box.appendChild(make("p", { className: "muted small", text: "Source: " + String(telemetry.source) }));
        if (data.read_at) box.appendChild(make("p", { className: "muted small", text: "Read at " + formatTime(data.read_at) + " · " + telemetryAgeLabel(data.read_at) }));
        const warnings = Array.isArray(data.warnings) ? data.warnings : [];
        warnings.forEach((warning) => box.appendChild(make("p", { text: "Warning: " + String(warning) })));
        box.appendChild(make("p", { className: "muted small", text: "Read-only snapshot. No arm, takeoff or upload command was sent. Preflight inputs below are filled for review." }));
      }
      setText("drone-telemetry-note", "Read-only snapshot loaded. The drone was not contacted for control.");
    } catch (error) {
      clearDroneTelemetry();
      setText("drone-telemetry-note", "");
      setError("drone-telemetry-error", friendlyApiError(error, "The read-only telemetry could not be read."));
    } finally {
      setBusy(button, false, "Reading…", "Read live telemetry (read-only)");
    }
  };

  const showMissionResult = (data) => {
    const box = byId("mission-result");
    if (!box) return;
    clearNode(box);
    box.hidden = false;
    const parts = [];
    if (data && data.mission) Object.assign(parts, []);
    const mission = data && data.mission ? data.mission : data;
    if (mission && typeof mission === "object") {
      if (mission.id) box.appendChild(make("strong", { text: "Mission " + mission.id }));
      const lines = [];
      if (mission.distance_m !== undefined) lines.push("Distance: " + formatNumber(mission.distance_m, 0) + " m");
      if (mission.estimated_seconds !== undefined) lines.push("Time estimate: " + formatNumber(mission.estimated_seconds, 0) + " s");
      if (mission.battery_estimate_percent !== undefined) lines.push("Battery estimate: " + formatNumber(mission.battery_estimate_percent, 0) + "%");
      if (mission.status) lines.push("Status: " + mission.status);
      if (mission.error) lines.push("Error: " + mission.error);
      if (Array.isArray(mission.safety)) lines.push("Safety: " + mission.safety.join(" "));
      lines.forEach((line) => box.appendChild(make("p", { text: line })));
    }
    const result = data && data.result ? data.result : data;
    if (result && (result.ok !== undefined || Array.isArray(result.checks))) {
      const preflight = data.preflight || result.preflight || result;
      if (preflight && preflight.ok !== undefined) {
        box.appendChild(make("p", { text: preflight.ok ? "Preflight passed." : "Preflight did not pass." }));
      }
      const checks = preflight && Array.isArray(preflight.checks) ? preflight.checks : [];
      checks.forEach((check) => {
        box.appendChild(make("p", { text: (check.ok ? "✓ " : "✗ ") + (check.label || check.id || "check") + (check.detail ? ": " + check.detail : "") }));
      });
    }
    if (data && Array.isArray(data.telemetry_warnings)) {
      data.telemetry_warnings.forEach((warning) => {
        box.appendChild(make("p", { className: "muted small", text: "Telemetry note: " + String(warning) }));
      });
    }
    if (data && data.message) box.appendChild(make("p", { text: String(data.message) }));
    if (data && data.report && typeof data.report === "object") renderAutoflyDetails(box, data.report);
  };

  const renderAutoflyDetails = (box, report) => {
    if (!box || !report || typeof report !== "object") return;
    const outcome = report.outcome && typeof report.outcome === "object" ? report.outcome : {};
    const lines = [];
    if (report.agent && typeof report.agent === "object" && report.agent.name) lines.push("Agent: " + String(report.agent.name) + (report.agent.style ? " (" + String(report.agent.style) + ")" : ""));
    const senses = Array.isArray(report.attachments) ? report.attachments : [];
    if (senses.length) lines.push("Senses: " + senses.map((item) => String((item && (item.name || item.kind)) || "sense")).join(", "));
    if (report.surroundings && typeof report.surroundings === "object" && report.surroundings.summary) {
      lines.push("Surroundings" + (report.surroundings.simulated ? " (simulated)" : "") + ": " + String(report.surroundings.summary));
    }
    if (outcome.waypoints_reached !== undefined) lines.push("Waypoints reached: " + String(outcome.waypoints_reached) + (outcome.waypoint_count !== undefined ? " of " + String(outcome.waypoint_count) : ""));
    if (outcome.battery_after_percent !== undefined) lines.push("Battery left: " + formatNumber(outcome.battery_after_percent, 1) + "%");
    if (outcome.returned_home) lines.push("Returned home: yes");
    if (outcome.safety_stop) lines.push("Safety stop: " + String(outcome.safety_stop));
    if (outcome.stop_reason) lines.push("Stop reason: " + String(outcome.stop_reason));
    lines.push("AI decisions used: " + (report.ai_used ? "yes" : "no"));
    lines.forEach((line) => box.appendChild(make("p", { text: line })));
    const steps = Array.isArray(report.steps) ? report.steps : [];
    steps.forEach((step) => {
      if (!step || typeof step !== "object") return;
      const parts = [String(step.action || "step")];
      if (step.waypoint && typeof step.waypoint === "object") parts.push("lat " + formatNumber(step.waypoint.lat, 5) + ", lon " + formatNumber(step.waypoint.lon, 5));
      if (step.battery_percent !== undefined) parts.push("battery " + formatNumber(step.battery_percent, 1) + "%");
      if (step.distance_m !== undefined) parts.push("home " + formatNumber(step.distance_m, 0) + " m");
      if (step.nearest_m !== undefined) parts.push("nearest " + formatNumber(step.nearest_m, 2) + " m");
      if (step.sight) parts.push("saw " + String(step.sight));
      if (step.ai) parts.push("AI");
      box.appendChild(make("p", { className: "muted small", text: "Step " + String(step.step || "") + ": " + parts.join(" · ") + (step.reason ? " — " + String(step.reason) : "") }));
    });
    const findings = Array.isArray(report.findings) ? report.findings : [];
    findings.forEach((finding) => box.appendChild(make("p", { text: "Finding: " + String(finding) })));
    const conversation = Array.isArray(report.conversation) ? report.conversation : [];
    conversation.forEach((event) => {
      if (!event || typeof event !== "object") return;
      const who = event.speaker === "drone" ? "Drone speaker" : "Nearby";
      const audio = event.speaker === "drone" ? (event.audio_available ? " [audio ready]" : " [text only: no local voice]") : "";
      box.appendChild(make("p", { text: who + ": " + String(event.text || "") + audio + (event.simulated ? " (simulated)" : "") }));
    });
    const notes = Array.isArray(report.notes) ? report.notes : [];
    notes.forEach((note) => box.appendChild(make("p", { className: "muted small", text: "Note: " + String(note) })));
  };

  const checkDroneTelemetry = async (id) => {
    setError("drone-add-error", "");
    try {
      const data = await request("/api/drones/telemetry", { method: "POST", body: { id }, timeout: 30000 });
      const telemetry = data.telemetry || data;
      toast(
        "Telemetry: battery " + (telemetry.battery_percent !== undefined ? telemetry.battery_percent + "%" : "?") +
        ", GPS " + (telemetry.gps_satellites !== undefined ? telemetry.gps_satellites : "?") +
        ", link " + (telemetry.link_ok === false ? "down" : "ok") + "."
      );
      await loadDrones();
    } catch (error) {
      setError("drone-add-error", friendlyApiError(error, "Telemetry could not be read."));
    }
  };

  const removeDrone = async (id, drone) => {
    if (!id) return;
    if (!window.confirm("Remove drone “" + String((drone && drone.name) || id) + "”? Its saved missions stay in the local log.")) return;
    setError("drone-add-error", "");
    try {
      await request("/api/drones/remove", { method: "POST", body: { id } });
      toast("Drone removed.");
      await loadDrones();
    } catch (error) {
      setError("drone-add-error", friendlyApiError(error, "The drone could not be removed."));
    }
  };

  const planMission = async (event) => {
    event.preventDefault();
    setError("mission-error", "");
    const resultBox = byId("mission-result");
    if (resultBox) resultBox.hidden = true;
    const waypointText = byId("mission-waypoints") ? byId("mission-waypoints").value.trim() : "";
    const lines = waypointText.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
    const waypoints = [];
    for (const line of lines) {
      const rawParts = line.split(",").map((part) => part.trim());
      const parts = rawParts.map((part) => Number(part));
      if (rawParts.length !== 2 || rawParts.some((part) => part === "") || !Number.isFinite(parts[0]) || !Number.isFinite(parts[1])) {
        setError("mission-error", "Each waypoint must look like: 37.7749,-122.4194");
        return;
      }
      waypoints.push({ lat: parts[0], lon: parts[1] });
    }
    if (!waypoints.length) {
      setError("mission-error", "Add at least one waypoint.");
      return;
    }
    const droneId = byId("mission-drone") ? byId("mission-drone").value : "";
    if (!droneId) {
      setError("mission-error", "Add and select a drone first.");
      return;
    }
    const altitudeRaw = byId("mission-altitude") ? byId("mission-altitude").value.trim() : "30";
    const speedRaw = byId("mission-speed") ? byId("mission-speed").value.trim() : "5";
    const altitude = Number(altitudeRaw);
    const speed = Number(speedRaw);
    if (altitudeRaw === "" || speedRaw === "" || !Number.isFinite(altitude) || !Number.isFinite(speed)) {
      setError("mission-error", "Enter a valid altitude and speed.");
      return;
    }
    const body = {
      drone_id: droneId,
      waypoints,
      altitude_m: altitude,
      speed_mps: speed,
      purpose: byId("mission-purpose") ? byId("mission-purpose").value.trim() || "inspection" : "inspection",
      payload: byId("mission-payload") ? byId("mission-payload").value : "camera"
    };
    const button = event.target.querySelector("button[type=submit]");
    setBusy(button, true, "Planning…", "Plan mission");
    try {
      const data = await request("/api/drones/plan", { method: "POST", body, timeout: 30000 });
      showMissionResult(data);
      toast("Mission planned. Check preflight before any simulation.");
      await loadDrones();
    } catch (error) {
      setError("mission-error", friendlyApiError(error, "The mission could not be planned."));
    } finally {
      setBusy(button, false, "Planning…", "Plan mission");
    }
  };

  const readPreflightTelemetryInputs = () => {
    const box = byId("drone-preflight-inputs");
    if (!box || box.hidden) return null;
    const telemetry = {};
    const numeric = [
      ["drone-preflight-battery", "battery_percent"],
      ["drone-preflight-gps", "gps_satellites"],
      ["drone-preflight-altitude", "altitude_m"],
      ["drone-preflight-distance", "distance_m"]
    ];
    numeric.forEach(([fieldId, key]) => {
      const node = byId(fieldId);
      if (!node) return;
      const raw = String(node.value || "").trim();
      if (!raw) return;
      const value = Number(raw);
      if (Number.isFinite(value)) telemetry[key] = value;
    });
    const link = byId("drone-preflight-link");
    if (link) telemetry.link_ok = Boolean(link.checked);
    const home = byId("drone-preflight-home");
    if (home) telemetry.home_set = Boolean(home.checked);
    return Object.keys(telemetry).length ? telemetry : null;
  };

  const preflightMission = async (id) => {
    setError("mission-error", "");
    try {
      const body = { mission_id: id };
      const telemetry = readPreflightTelemetryInputs();
      if (telemetry) body.telemetry = telemetry;
      const data = await request("/api/drones/preflight", { method: "POST", body, timeout: 30000 });
      const preflight = data.preflight || data;
      showMissionResult({ ...data, preflight });
      const box = byId("mission-result");
      if (box) {
        box.hidden = false;
        box.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    } catch (error) {
      setError("mission-error", friendlyApiError(error, "Preflight could not run."));
    }
  };

  const parseSurroundingsText = (text) => {
    const lines = String(text || "").split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
    if (!lines.length) return null;
    if (lines.length > 20) throw new Error("Use 20 surroundings lines or fewer.");
    const result = {};
    lines.forEach((line) => {
      const splitAt = line.indexOf(":");
      if (splitAt < 1) throw new Error("Each surroundings line must look like: camera: one person at the gate");
      const left = line.slice(0, splitAt).trim();
      const right = line.slice(splitAt + 1).trim();
      if (!right) throw new Error("Each surroundings line needs a reading after the colon.");
      const leftParts = left.split(/\s+/);
      const kind = leftParts[0].toLowerCase();
      const label = leftParts.slice(1).join(" ").trim();
      if (!["camera", "wifi", "sonar", "lidar", "custom", "notes"].includes(kind)) {
        throw new Error("Unknown sense kind: " + kind + ". Use camera, wifi, sonar, lidar, custom, or notes.");
      }
      if (kind === "sonar" || kind === "lidar") {
        const value = Number(right);
        if (!Number.isFinite(value) || value < 0) {
          throw new Error("Sonar and lidar lines need a distance in metres, for example sonar front_m: 2.4");
        }
        const key = ((label || "nearest").toLowerCase().replace(/\s+/g, "_").replace(/_m$/, "")) + "_m";
        if (!result[kind] || typeof result[kind] !== "object") result[kind] = {};
        result[kind][key] = value;
        return;
      }
      if (kind === "custom") {
        if (!label) throw new Error("Custom lines must look like: custom probe: 22% moisture");
        if (!Array.isArray(result.custom)) result.custom = [];
        result.custom.push({ name: label, reading: right });
        return;
      }
      if (!Array.isArray(result[kind])) result[kind] = [];
      result[kind].push(right);
    });
    return Object.keys(result).length ? result : null;
  };

  const showAutoflyError = (message, focusId) => {
    setError("autofly-error", message);
    const form = byId("autofly-form");
    const details = form ? form.closest("details") : null;
    if (details) details.open = true;
    const errorNode = byId("autofly-error");
    if (errorNode && typeof errorNode.scrollIntoView === "function") {
      try { errorNode.scrollIntoView({ behavior: "smooth", block: "center" }); } catch (ignored) { /* ignore */ }
    }
    const field = focusId ? byId(focusId) : null;
    if (field && typeof field.focus === "function") {
      try { field.focus({ preventScroll: true }); } catch (ignored) { /* ignore */ }
    }
  };

  const planWithAi = async (event) => {
    event.preventDefault();
    setError("autofly-error", "");
    const resultBox = byId("autofly-result");
    if (resultBox) {
      clearNode(resultBox);
      resultBox.hidden = true;
    }
    const droneId = byId("mission-drone") ? byId("mission-drone").value : "";
    if (!droneId) {
      setError("autofly-error", "Add and select a drone first.");
      return;
    }
    const goal = byId("autofly-goal") ? byId("autofly-goal").value.trim() : "";
    if (!goal) {
      setError("autofly-error", "Enter a task goal.");
      return;
    }
    const body = { drone_id: droneId, goal };
    const taskData = byId("autofly-task-data") ? byId("autofly-task-data").value.trim() : "";
    if (taskData) body.task_data = taskData;
    const centerText = byId("autofly-center") ? byId("autofly-center").value.trim() : "";
    if (centerText) {
      const parts = centerText.split(",").map((part) => part.trim());
      const lat = Number(parts[0]);
      const lon = Number(parts[1]);
      if (parts.length !== 2 || parts.some((part) => part === "") || !Number.isFinite(lat) || !Number.isFinite(lon)) {
        setError("autofly-error", "Centre must look like: 40.0,-105.0");
        return;
      }
      body.center = { lat, lon };
    }
    const radiusText = byId("autofly-radius") ? byId("autofly-radius").value.trim() : "";
    if (radiusText) {
      const radius = Number(radiusText);
      if (!Number.isFinite(radius) || radius <= 0) {
        setError("autofly-error", "Enter a valid radius in metres.");
        return;
      }
      body.radius_m = radius;
    }
    const button = event.target.querySelector("button[type=submit]");
    setBusy(button, true, "Planning…", "Plan with AI");
    try {
      const data = await request("/api/drones/autopilot/plan", { method: "POST", body, timeout: 120000 });
      const mission = data && data.mission ? data.mission : data;
      if (resultBox && mission && typeof mission === "object") {
        clearNode(resultBox);
        resultBox.hidden = false;
        resultBox.appendChild(make("strong", { text: "AI mission " + String(mission.id || "") }));
        const summary = mission.ai_plan && mission.ai_plan.summary ? String(mission.ai_plan.summary) : "";
        if (summary) resultBox.appendChild(make("p", { text: "AI summary: " + summary }));
        const lines = [];
        if (mission.waypoint_count !== undefined) lines.push("Waypoints: " + String(mission.waypoint_count));
        if (mission.distance_m !== undefined) lines.push("Distance: " + formatNumber(mission.distance_m, 0) + " m");
        if (mission.estimated_seconds !== undefined) lines.push("Time estimate: " + formatNumber(mission.estimated_seconds, 0) + " s");
        if (mission.battery_estimate_percent !== undefined) lines.push("Battery estimate: " + formatNumber(mission.battery_estimate_percent, 0) + "%");
        if (mission.geofence_source) lines.push("Geofence from: " + String(mission.geofence_source));
        lines.forEach((line) => resultBox.appendChild(make("p", { text: line })));
        resultBox.appendChild(make("p", { className: "muted small", text: "Review the plan, then use Preflight and AI auto-fly in the missions list. No real drone was contacted." }));
        if (typeof resultBox.scrollIntoView === "function") {
          try { resultBox.scrollIntoView({ behavior: "smooth", block: "nearest" }); } catch (ignored) { /* ignore */ }
        }
      }
      toast("AI planned the mission. Check preflight before auto-fly.");
      await loadDrones();
    } catch (error) {
      setError("autofly-error", friendlyApiError(error, "The AI could not plan the mission."));
    } finally {
      setBusy(button, false, "Planning…", "Plan with AI");
    }
  };

  let autoflyBusy = false;

  const autoFlyMission = async (id, button) => {
    if (autoflyBusy) {
      toast("AI auto-fly is already running. Wait for it to finish.");
      return;
    }
    autoflyBusy = true;
    const trigger = button || null;
    setError("mission-error", "");
    setError("autofly-error", "");
    const repliesRaw = byId("autofly-replies") ? byId("autofly-replies").value : "";
    const replies = repliesRaw.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).slice(0, 6);
    const taskData = byId("autofly-task-data") ? byId("autofly-task-data").value.trim() : "";
    const body = { mission_id: id, confirm: false };
    if (replies.length) body.replies = replies;
    if (taskData) body.task_data = taskData;
    const surroundingsRaw = byId("autofly-surroundings") ? byId("autofly-surroundings").value : "";
    try {
      const surroundings = parseSurroundingsText(surroundingsRaw);
      if (surroundings) body.surroundings = surroundings;
    } catch (error) {
      autoflyBusy = false;
      showAutoflyError((error && error.message) || "Surroundings could not be read.", "autofly-surroundings");
      return;
    }
    const busyLabel = "Flying…";
    setBusy(trigger, true, busyLabel, "AI auto-fly");
    try {
      const data = await request("/api/drones/autopilot/fly", { method: "POST", body, timeout: 120000 });
      showMissionResult(data);
      const box = byId("mission-result");
      if (box) {
        box.hidden = false;
        box.scrollIntoView({ behavior: "smooth", block: "start" });
      }
      toast(data.message || "Auto-fly finished.");
      await loadDrones();
    } catch (error) {
      showAutoflyError(friendlyApiError(error, "The AI auto-fly run could not start."));
    } finally {
      autoflyBusy = false;
      if (trigger && document.body.contains(trigger)) setBusy(trigger, false, busyLabel, "AI auto-fly");
    }
  };

  const currentAgentDrone = () => {
    const payload = state.drones || {};
    const drones = Array.isArray(payload.drones) ? payload.drones : [];
    const select = byId("agent-drone");
    const id = select ? select.value : "";
    return drones.find((drone) => String(drone.id || "") === id) || null;
  };

  const fillAgentForm = (drone) => {
    const agent = drone && drone.agent && typeof drone.agent === "object" ? drone.agent : null;
    if (byId("agent-name")) byId("agent-name").value = agent ? String(agent.name || "") : "";
    if (byId("agent-role")) byId("agent-role").value = agent ? String(agent.role || "") : "";
    if (byId("agent-style")) byId("agent-style").value = agent ? String(agent.style || "calm") : "calm";
    if (byId("agent-traits")) byId("agent-traits").value = agent && Array.isArray(agent.traits) ? agent.traits.join(", ") : "";
    if (byId("agent-remove")) byId("agent-remove").disabled = !agent;
    if (byId("agent-forget")) byId("agent-forget").disabled = !agent || !Number(drone && drone.agent_memory_count);
    setText("agent-note", agent
      ? "Saved agent: " + String(agent.name || "") + " · remembers " + String(Number(drone && drone.agent_memory_count) || 0) + " note(s)."
      : "No agent yet. Pick a name, like Huginn or Muninn.");
  };

  const openAgentGuide = (id) => {
    const node = byId("agent-guide-" + id);
    if (!node) return;
    node.open = true;
    if (typeof node.scrollIntoView === "function") node.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };

  const renderAgentGuides = () => {
    const box = byId("agent-guides");
    if (!box) return;
    clearNode(box);
    const payload = state.drones || {};
    const catalog = payload.agent_catalog && typeof payload.agent_catalog === "object" ? payload.agent_catalog : {};
    const guides = Array.isArray(catalog.guides) ? catalog.guides : [];
    if (!guides.length) {
      renderListEmpty(box, "No build guides were returned.");
      return;
    }
    const list = (items) => {
      const ul = make("ul", { className: "guide-list" });
      (Array.isArray(items) ? items : []).forEach((item) => ul.appendChild(make("li", { text: String(item) })));
      return ul;
    };
    guides.forEach((guide) => {
      const details = make("details", { className: "tool-section", id: "agent-guide-" + String(guide.id || "") });
      details.appendChild(make("summary", { text: String(guide.name || guide.kind || "Guide") + (guide.difficulty ? " · " + String(guide.difficulty) : "") }));
      details.appendChild(make("p", { text: String(guide.summary || "") }));
      if (guide.best_for) details.appendChild(make("p", { className: "muted small", text: "Best for: " + String(guide.best_for) }));
      [["Parts", guide.parts], ["Tools", guide.tools], ["Make it", guide.steps], ["Install it on the drone", guide.install], ["Safety", guide.safety]].forEach(([title, items]) => {
        if (!Array.isArray(items) || !items.length) return;
        details.appendChild(make("h5", { text: title }));
        details.appendChild(list(items));
      });
      if (guide.limits) details.appendChild(make("p", { className: "muted small", text: "Limits: " + String(guide.limits) }));
      if (guide.privacy) details.appendChild(make("p", { className: "muted small", text: "Privacy: " + String(guide.privacy) }));
      if (guide.offgrid) details.appendChild(make("p", { text: "OffGrid hookup: " + String(guide.offgrid) }));
      box.appendChild(details);
    });
  };

  const syncAgentSelection = () => {
    setError("agent-error", "");
    setError("attachment-error", "");
    const drone = currentAgentDrone();
    fillAgentForm(drone);
    const attachmentsBox = byId("agent-attachments");
    const suggestionsBox = byId("agent-suggestions");
    const attachments = drone && Array.isArray(drone.attachments) ? drone.attachments : [];
    const suggestions = drone && Array.isArray(drone.attachment_suggestions) ? drone.attachment_suggestions : [];
    if (attachmentsBox) {
      clearNode(attachmentsBox);
      if (!drone) renderListEmpty(attachmentsBox, "Add a drone first.");
      else if (!attachments.length) renderListEmpty(attachmentsBox, "No senses added yet.");
      attachments.forEach((item) => {
        attachmentsBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(item.name || item.kind || "Sense") }),
              make("span", { className: "item-detail", text: [String(item.kind || ""), item.notes ? String(item.notes) : ""].filter(Boolean).join(" · ") })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", { type: "button", className: "button small danger", text: "Remove", on: { click: () => removeAttachment(String(item.id || ""), String(item.name || item.kind || "this sense")) } })
            ])
          ])
        );
      });
    }
    if (suggestionsBox) {
      clearNode(suggestionsBox);
      if (!drone) renderListEmpty(suggestionsBox, "Add a drone to see suggestions.");
      else if (!suggestions.length) renderListEmpty(suggestionsBox, "This drone has every suggested sense.");
      suggestions.forEach((item) => {
        suggestionsBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(item.name || item.kind || "Sense") }),
              make("span", { className: "item-detail", text: String(item.reason || "") })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", { type: "button", className: "button small secondary", text: "Show guide", on: { click: () => openAgentGuide(String(item.id || "")) } })
            ])
          ])
        );
      });
    }
  };

  const renderAgentPanel = (drones, payload) => {
    const select = byId("agent-drone");
    if (select) {
      const current = select.value;
      clearNode(select);
      drones.forEach((drone) => {
        const id = String(drone.id || "");
        const label = String(drone.name || id || "Drone") + (drone.agent && drone.agent.name ? " · " + String(drone.agent.name) : "");
        select.appendChild(make("option", { value: id, text: label }));
      });
      if (current && drones.some((drone) => String(drone.id || "") === current)) {
        select.value = current;
      } else if (drones.length) {
        select.value = String(drones[0].id || "");
      }
    }
    renderAgentGuides();
    syncAgentSelection();
  };

  const saveAgent = async (event) => {
    event.preventDefault();
    setError("agent-error", "");
    const drone = currentAgentDrone();
    if (!drone) {
      setError("agent-error", "Add and select a drone first.");
      return;
    }
    const name = byId("agent-name") ? byId("agent-name").value.trim() : "";
    if (!name) {
      setError("agent-error", "Enter an agent name.");
      return;
    }
    const body = {
      drone_id: String(drone.id || ""),
      name,
      role: byId("agent-role") ? byId("agent-role").value.trim() : "",
      style: byId("agent-style") ? byId("agent-style").value : "calm",
      traits: byId("agent-traits") ? byId("agent-traits").value.split(",").map((part) => part.trim()).filter(Boolean) : []
    };
    const button = event.target.querySelector("button[type=submit]");
    setBusy(button, true, "Saving…", "Save agent");
    try {
      await request("/api/drones/agent", { method: "POST", body, timeout: 30000 });
      toast("Agent saved on " + String(drone.name || "the drone") + ".");
      await loadDrones();
    } catch (error) {
      setError("agent-error", friendlyApiError(error, "The agent could not be saved."));
    } finally {
      setBusy(button, false, "Saving…", "Save agent");
    }
  };

  const removeAgent = async () => {
    const drone = currentAgentDrone();
    if (!drone || !drone.agent) return;
    if (!window.confirm("Remove the agent “" + String(drone.agent.name || "") + "” and its memories from this drone?")) return;
    setError("agent-error", "");
    try {
      await request("/api/drones/agent/remove", { method: "POST", body: { drone_id: String(drone.id || "") }, timeout: 30000 });
      toast("Agent removed.");
      await loadDrones();
    } catch (error) {
      setError("agent-error", friendlyApiError(error, "The agent could not be removed."));
    }
  };

  const forgetAgentMemories = async () => {
    const drone = currentAgentDrone();
    if (!drone || !drone.agent) return;
    if (!window.confirm("Forget what " + String(drone.agent.name || "this agent") + " remembers from earlier flights?")) return;
    setError("agent-error", "");
    try {
      const data = await request("/api/drones/agent/forget", { method: "POST", body: { drone_id: String(drone.id || "") }, timeout: 30000 });
      toast(data && data.cleared ? "Cleared " + String(data.cleared) + " memory note(s)." : "No memories to clear.");
      await loadDrones();
    } catch (error) {
      setError("agent-error", friendlyApiError(error, "The memories could not be cleared."));
    }
  };

  const addAttachment = async (event) => {
    event.preventDefault();
    setError("attachment-error", "");
    const drone = currentAgentDrone();
    if (!drone) {
      setError("attachment-error", "Add and select a drone first.");
      return;
    }
    const body = {
      drone_id: String(drone.id || ""),
      kind: byId("attachment-kind") ? byId("attachment-kind").value : "camera",
      name: byId("attachment-name") ? byId("attachment-name").value.trim() : "",
      notes: byId("attachment-notes") ? byId("attachment-notes").value.trim() : ""
    };
    const button = event.target.querySelector("button[type=submit]");
    setBusy(button, true, "Adding…", "Add sense");
    try {
      await request("/api/drones/attachment/add", { method: "POST", body, timeout: 30000 });
      if (byId("attachment-name")) byId("attachment-name").value = "";
      if (byId("attachment-notes")) byId("attachment-notes").value = "";
      toast("Sense added.");
      await loadDrones();
    } catch (error) {
      setError("attachment-error", friendlyApiError(error, "The sense could not be added."));
    } finally {
      setBusy(button, false, "Adding…", "Add sense");
    }
  };

  const removeAttachment = async (id, name) => {
    const drone = currentAgentDrone();
    if (!drone || !id) return;
    if (!window.confirm("Remove the sense “" + String(name || id) + "” from this drone?")) return;
    setError("attachment-error", "");
    try {
      await request("/api/drones/attachment/remove", { method: "POST", body: { drone_id: String(drone.id || ""), attachment_id: id }, timeout: 30000 });
      toast("Sense removed.");
      await loadDrones();
    } catch (error) {
      setError("attachment-error", friendlyApiError(error, "The sense could not be removed."));
    }
  };

  const executeMission = async (id, confirmHardware) => {
    setError("mission-error", "");
    if (confirmHardware && !window.confirm("Run this mission on connected hardware? Confirm the preflight checks and keep a person ready to stop it.")) return;
    try {
      const data = await request("/api/drones/execute", {
        method: "POST",
        body: { mission_id: id, confirm: Boolean(confirmHardware) },
        timeout: 60000
      });
      showMissionResult(data);
      toast(data.message || "Simulation finished.");
      await loadDrones();
    } catch (error) {
      setError("mission-error", friendlyApiError(error, "The simulated mission could not run."));
    }
  };

  const bindSecurity = () => {
    const refresh = byId("security-refresh");
    if (refresh) refresh.addEventListener("click", () => loadSecurity().catch((error) => setError("security-error", friendlyApiError(error, "Security checks could not run."))));
    const exportReport = byId("security-export-report");
    if (exportReport) exportReport.addEventListener("click", exportSecurityReport);
    const safetyEval = byId("security-run-safety-eval");
    if (safetyEval) safetyEval.addEventListener("click", runSafetyEval);
    const aiFix = byId("security-ai-fix");
    if (aiFix) aiFix.addEventListener("click", runSecurityAutofix);
    const clearHistory = byId("security-ai-fix-history-clear");
    if (clearHistory) clearHistory.addEventListener("click", clearSecurityFixHistory);
    const telemetryForm = byId("drone-telemetry-read-form");
    if (telemetryForm) telemetryForm.addEventListener("submit", readDroneTelemetry);
    const autoflyForm = byId("autofly-form");
    if (autoflyForm) autoflyForm.addEventListener("submit", planWithAi);
    const agentDrone = byId("agent-drone");
    if (agentDrone) agentDrone.addEventListener("change", syncAgentSelection);
    const agentForm = byId("agent-form");
    if (agentForm) agentForm.addEventListener("submit", saveAgent);
    const agentRemove = byId("agent-remove");
    if (agentRemove) agentRemove.addEventListener("click", removeAgent);
    const agentForget = byId("agent-forget");
    if (agentForget) agentForget.addEventListener("click", forgetAgentMemories);
    const attachmentForm = byId("attachment-form");
    if (attachmentForm) attachmentForm.addEventListener("submit", addAttachment);
    const ackAll = byId("security-ack-all");
    if (ackAll) ackAll.addEventListener("click", () => acknowledgeSecurity(""));
    const eventForm = byId("security-event-form");
    if (eventForm) eventForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("security-error", "");
      const title = byId("security-event-title") ? byId("security-event-title").value.trim() : "";
      const detail = byId("security-event-detail") ? byId("security-event-detail").value.trim() : "";
      const severity = byId("security-event-severity") ? byId("security-event-severity").value : "info";
      if (!title) {
        setError("security-error", "Enter a title for the note.");
        return;
      }
      try {
        await request("/api/security/events", {
          method: "POST",
          body: { kind: "note", title, detail, severity },
          timeout: 30000
        });
        if (byId("security-event-title")) byId("security-event-title").value = "";
        if (byId("security-event-detail")) byId("security-event-detail").value = "";
        toast("Incident note saved locally.");
        await loadSecurity();
      } catch (error) {
        setError("security-error", friendlyApiError(error, "The note could not be saved."));
      }
    });
    const dronesRefresh = byId("drones-refresh");
    if (dronesRefresh) dronesRefresh.addEventListener("click", () => loadDrones().catch((error) => setError("drone-add-error", friendlyApiError(error, "Drones could not load."))));
    const dronesExport = byId("drones-export-report");
    if (dronesExport) dronesExport.addEventListener("click", exportDroneReport);
    const droneForm = byId("drone-form");
    if (droneForm) droneForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("drone-add-error", "");
      const button = droneForm.querySelector("button[type=submit]");
      setBusy(button, true, "Adding…", "Add drone");
      try {
        await request("/api/drones/add", {
          method: "POST",
          body: {
            name: byId("drone-name") ? byId("drone-name").value.trim() : "",
            kind: byId("drone-kind") ? byId("drone-kind").value : "simulator",
            endpoint: byId("drone-endpoint") ? byId("drone-endpoint").value.trim() : "",
            notes: byId("drone-notes") ? byId("drone-notes").value.trim() : "",
            capabilities: {
              speaker: Boolean(byId("drone-cap-speaker") && byId("drone-cap-speaker").checked),
              microphone: Boolean(byId("drone-cap-microphone") && byId("drone-cap-microphone").checked)
            }
          },
          timeout: 30000
        });
        if (byId("drone-name")) byId("drone-name").value = "";
        if (byId("drone-endpoint")) byId("drone-endpoint").value = "";
        if (byId("drone-notes")) byId("drone-notes").value = "";
        if (byId("drone-cap-speaker")) byId("drone-cap-speaker").checked = false;
        if (byId("drone-cap-microphone")) byId("drone-cap-microphone").checked = false;
        toast("Drone added.");
        await loadDrones();
      } catch (error) {
        setError("drone-add-error", friendlyApiError(error, "The drone could not be added."));
      } finally {
        setBusy(button, false, "Adding…", "Add drone");
      }
    });
    const missionForm = byId("mission-form");
    if (missionForm) missionForm.addEventListener("submit", planMission);
  };
