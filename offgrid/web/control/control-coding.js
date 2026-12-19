/* OffGrid Command Center: coding workspace. */
"use strict";

  /* ---------------------------------------------------------------- */
  /* Coding                                                          */
  /* ---------------------------------------------------------------- */

  const openCodingFile = async (path) => {
    setError("coding-error", "");
    setText("coding-save-note", "");
    const clean = String(path || "").trim();
    if (!clean) {
      setError("coding-error", "Enter a workspace file path.");
      return;
    }
    try {
      const data = await request("/api/coding/read", { method: "POST", body: { path: clean }, timeout: 30000 });
      const content = typeof data === "string" ? data : data.content !== undefined ? data.content : data.text || "";
      const shown = typeof data === "object" && data.path ? data.path : clean;
      if (byId("coding-file-path")) byId("coding-file-path").value = shown;
      if (byId("coding-editor")) byId("coding-editor").value = content;
      state.codingOpenPath = shown;
      setText("coding-save-note", "Opened " + shown + ". Save writes only after your confirmation.");
    } catch (error) {
      state.codingOpenPath = "";
      if (byId("coding-editor")) byId("coding-editor").value = "";
      setText("coding-save-note", "");
      setError("coding-error", friendlyApiError(error, "That file could not be opened."));
    }
  };

  const renderCodingFileList = (info) => {
    const box = byId("coding-file-list");
    if (!box) return;
    clearNode(box);
    const files = Array.isArray(info && info.files) ? info.files : [];
    if (!files.length) {
      box.appendChild(make("p", { className: "empty-note", text: "No workspace files yet." }));
      return;
    }
    files.slice(0, 120).forEach((path) => {
      const clean = String(path || "");
      if (!clean) return;
      box.appendChild(make("button", {
        type: "button",
        className: "file-button",
        text: clean,
        title: "Open " + clean,
        disabled: !clean,
        on: { click: () => openCodingFile(clean) }
      }));
    });
  };

  const createCodingFile = async () => {
    const path = byId("coding-file-path") ? byId("coding-file-path").value.trim() : "";
    if (!path) {
      setError("coding-error", "Enter a workspace file path in the open field first.");
      return;
    }
    if (!window.confirm("Create a new empty file at “" + path + "”?")) return;
    setError("coding-error", "");
    try {
      await request("/api/coding/write", {
        method: "POST",
        body: { path, content: "", confirm: true },
        timeout: 30000
      });
      await loadCoding();
      await openCodingFile(path);
      setText("coding-save-note", "Created empty file " + path + ".");
      toast("Empty file created.");
    } catch (error) {
      setError("coding-error", friendlyApiError(error, "The file could not be created."));
    }
  };

  const renameCodingFile = async () => {
    const current = String(state.codingOpenPath || (byId("coding-file-path") ? byId("coding-file-path").value.trim() : ""));
    if (!current) {
      setError("coding-error", "Open a file before renaming it.");
      return;
    }
    const next = askPrompt("Rename “" + current + "” to a new workspace path", current);
    if (next === null) return;
    const newPath = next.trim();
    if (!newPath || newPath === current) return;
    if (!window.confirm("Rename “" + current + "” to “" + newPath + "”?")) return;
    setError("coding-error", "");
    try {
      await request("/api/coding/rename", {
        method: "POST",
        body: { path: current, new_path: newPath, confirm: true },
        timeout: 30000
      });
      state.codingOpenPath = newPath;
      if (byId("coding-file-path")) byId("coding-file-path").value = newPath;
      toast("File renamed.");
      await loadCoding();
    } catch (error) {
      setError("coding-error", friendlyApiError(error, "The file could not be renamed."));
    }
  };

  const deleteCodingFile = async () => {
    const path = String(state.codingOpenPath || (byId("coding-file-path") ? byId("coding-file-path").value.trim() : ""));
    if (!path) {
      setError("coding-error", "Open a file before deleting it.");
      return;
    }
    if (!window.confirm("Delete “" + path + "” from this local workspace? This cannot be undone.")) return;
    setError("coding-error", "");
    try {
      await request("/api/coding/delete", {
        method: "POST",
        body: { path, confirm: true },
        timeout: 30000
      });
      state.codingOpenPath = "";
      if (byId("coding-editor")) byId("coding-editor").value = "";
      if (byId("coding-file-path")) byId("coding-file-path").value = "";
      setText("coding-save-note", "Deleted " + path + ".");
      toast("File deleted.");
      await loadCoding();
    } catch (error) {
      setError("coding-error", friendlyApiError(error, "The file could not be deleted."));
    }
  };

  const renderCoding = (data) => {
    const info = data || {};
    state.coding = info;
    setText("coding-root", info.root ? "Workspace: " + info.root : "Workspace files and the local coding team.");
    const tree = byId("coding-tree");
    if (tree) tree.textContent = typeof info.tree === "string" ? info.tree : (Array.isArray(info.files) ? info.files.join("\n") : "No files listed yet.");
    renderCodingFileList(info);
    const recentBox = byId("coding-recent");
    if (recentBox) {
      clearNode(recentBox);
      const runs = Array.isArray(info.recent_runs) ? info.recent_runs : Array.isArray(info.runs) ? info.runs : [];
      if (!runs.length) recentBox.appendChild(make("li", { text: "No recent coding runs. Start a local task when the model is ready." }));
      runs.slice(0, 8).forEach((run) => {
        const line = typeof run === "string" ? run : [run.task || run.title || "Run", run.at || run.created_at ? formatTime(run.at || run.created_at) : "", run.verify_ok === true ? "tests passed" : run.verify_ok === false ? "tests failed" : ""].filter(Boolean).join(" · ");
        recentBox.appendChild(make("li", { text: String(line) }));
      });
    }
    renderWorkbench(info.workbench || {});
  };

  const renderWorkbench = (workbench) => {
    const wb = workbench && typeof workbench === "object" ? workbench : {};
    const pending = Array.isArray(wb.pending) ? wb.pending : [];
    const undo = Array.isArray(wb.undo) ? wb.undo : [];
    setText("coding-workbench-state", "Pending: " + Number(wb.pending_count !== undefined ? wb.pending_count : pending.length) + " · Undo steps: " + Number(wb.undo_count !== undefined ? wb.undo_count : undo.length));
    const pendingBox = byId("coding-workbench-pending");
    if (pendingBox) {
      clearNode(pendingBox);
      if (!pending.length) pendingBox.appendChild(make("p", { className: "empty-note", text: "No pending proposals." }));
      pending.forEach((item) => {
        const id = String(item.id || "");
        const pathName = String(item.path || "file");
        pendingBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: pathName + (item.is_new ? " (new)" : "") }),
              make("span", { className: "item-detail", text: String(item.summary || item.task || "") })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", {
                type: "button",
                className: "button small secondary",
                text: "Review",
                on: { click: () => showWorkbenchProposal(item) }
              }),
              make("button", {
                type: "button",
                className: "button small danger",
                text: "Reject",
                disabled: !id,
                on: { click: () => rejectWorkbenchProposal(id) }
              })
            ])
          ])
        );
      });
    }
    const undoBox = byId("coding-workbench-undo");
    if (undoBox) {
      clearNode(undoBox);
      if (!undo.length) undoBox.appendChild(make("p", { className: "empty-note", text: "No applied changes to undo." }));
      undo.slice().reverse().forEach((entry) => {
        undoBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(entry.path || "file") }),
              make("span", { className: "item-detail", text: [String(entry.summary || ""), entry.applied_at ? formatTime(entry.applied_at) : ""].filter(Boolean).join(" · ") })
            ])
          ])
        );
      });
    }
    const historyBox = byId("coding-workbench-history");
    if (historyBox) {
      clearNode(historyBox);
      const history = Array.isArray(wb.history) ? wb.history : [];
      if (!history.length) historyBox.appendChild(make("p", { className: "empty-note", text: "No workbench history yet." }));
      history.slice().reverse().forEach((entry) => {
        const when = entry.at || entry.applied_at || entry.created_at || entry.time || 0;
        historyBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(entry.action || "change") + " · " + String(entry.path || "file") }),
              make("span", { className: "item-detail", text: [String(entry.summary || ""), when ? formatTime(when) : ""].filter(Boolean).join(" · ") })
            ])
          ])
        );
      });
    }
    const undoBtn = byId("coding-workbench-undo-btn");
    if (undoBtn) undoBtn.disabled = !undo.length;
  };

  const buildProposalDiffLines = (proposal) => {
    const rows = [];
    const before = proposal && typeof proposal.before === "string" ? proposal.before : null;
    const after = proposal && typeof proposal.after === "string" ? proposal.after : null;
    if (before !== null && after !== null) {
      const oldLines = before.split(/\r?\n/);
      const newLines = after.split(/\r?\n/);
      if (oldLines.length <= 500 && newLines.length <= 500) {
        const dp = Array.from({ length: oldLines.length + 1 }, () => new Uint16Array(newLines.length + 1));
        for (let i = oldLines.length - 1; i >= 0; i -= 1) {
          for (let j = newLines.length - 1; j >= 0; j -= 1) {
            dp[i][j] = oldLines[i] === newLines[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
          }
        }
        let i = 0;
        let j = 0;
        let oldNo = 1;
        let newNo = 1;
        while (i < oldLines.length && j < newLines.length) {
          if (oldLines[i] === newLines[j]) {
            rows.push({ kind: "same", text: oldLines[i], oldNo: oldNo++, newNo: newNo++ });
            i += 1;
            j += 1;
          } else if (dp[i + 1][j] >= dp[i][j + 1]) {
            rows.push({ kind: "del", text: oldLines[i], oldNo: oldNo++, newNo: "" });
            i += 1;
          } else {
            rows.push({ kind: "add", text: newLines[j], oldNo: "", newNo: newNo++ });
            j += 1;
          }
        }
        while (i < oldLines.length) rows.push({ kind: "del", text: oldLines[i++], oldNo: oldNo++, newNo: "" });
        while (j < newLines.length) rows.push({ kind: "add", text: newLines[j++], oldNo: "", newNo: newNo++ });
        return rows;
      }
    }
    const diff = String((proposal && proposal.diff) || "").split(/\r?\n/);
    let oldNo = 1;
    let newNo = 1;
    diff.forEach((line) => {
      if (line.startsWith("--- ") || line.startsWith("+++ ") || line.startsWith("\\ No newline")) return;
      const hunk = /^@@\s+-(\d+)(?:,\d+)?\s+\+(\d+)/.exec(line);
      if (hunk) {
        oldNo = Number(hunk[1]) || 1;
        newNo = Number(hunk[2]) || 1;
        return;
      }
      if (line.startsWith("+")) rows.push({ kind: "add", text: line.slice(1), oldNo: "", newNo: newNo++ });
      else if (line.startsWith("-")) rows.push({ kind: "del", text: line.slice(1), oldNo: oldNo++, newNo: "" });
      else {
        const text = line.startsWith(" ") ? line.slice(1) : line;
        rows.push({ kind: "same", text, oldNo: oldNo++, newNo: newNo++ });
      }
    });
    return rows;
  };

  const renderProposalDiff = (proposal) => {
    const rows = buildProposalDiffLines(proposal || {});
    const adds = rows.filter((row) => row.kind === "add").length;
    const dels = rows.filter((row) => row.kind === "del").length;
    const wrap = make("div", { className: "diff-wrap" }, [
      make("p", { className: "diff-meta muted small", text: "+" + adds + " additions · −" + dels + " removals · line numbers show before and after" })
    ]);
    if (!rows.length) {
      wrap.appendChild(make("pre", { text: String((proposal && proposal.diff) || "(no diff text)") }));
      return wrap;
    }
    const diffBox = make("div", { className: "diff-box", role: "region", "aria-label": "Proposed before and after diff" });
    rows.forEach((row) => {
      const sign = row.kind === "add" ? "+" : row.kind === "del" ? "−" : " ";
      diffBox.appendChild(make("div", { className: "diff-line diff-" + row.kind }, [
        make("span", { className: "diff-lineno", text: row.oldNo === "" ? "" : String(row.oldNo) }),
        make("span", { className: "diff-lineno", text: row.newNo === "" ? "" : String(row.newNo) }),
        make("span", { className: "diff-sign", text: sign }),
        make("code", { text: row.text })
      ]));
    });
    wrap.appendChild(diffBox);
    return wrap;
  };

  const exportWorkbenchSummary = () => {
    const wb = state.coding && state.coding.workbench && typeof state.coding.workbench === "object" ? state.coding.workbench : {};
    const pending = Array.isArray(wb.pending) ? wb.pending : [];
    const proposal = state.workbenchProposal || pending[0] || null;
    const lines = ["# OffGrid coding change summary", "", "Generated: " + formatTime(new Date()), ""];
    if (proposal) {
      lines.push("## Pending change", "", "- File: " + String(proposal.path || "file"), "- New file: " + (proposal.is_new ? "yes" : "no"));
      if (proposal.summary) lines.push("- Summary: " + String(proposal.summary));
      if (proposal.task) lines.push("- Task: " + String(proposal.task));
      lines.push("", "```diff", String(proposal.diff || "(no diff text)"), "```", "");
    } else {
      lines.push("No pending workbench change is selected.", "");
    }
    const undo = Array.isArray(wb.undo) ? wb.undo : [];
    if (undo.length) {
      lines.push("## Undo history", "");
      undo.forEach((entry) => lines.push("- " + String((entry && (entry.path || "file")) || "file") + (entry && entry.summary ? ": " + String(entry.summary) : "")));
      lines.push("");
    }
    const history = Array.isArray(wb.history) ? wb.history : [];
    if (history.length) {
      lines.push("## Workbench history", "");
      history.slice(-20).forEach((entry) => lines.push("- " + String((entry && (entry.action || "change")) || "change") + " · " + String((entry && (entry.path || "file")) || "file") + (entry && entry.summary ? ": " + String(entry.summary) : "")));
      lines.push("");
    }
    if (downloadTextFile("offgrid-workbench-" + dateStamp() + ".md", lines.join("\n"), "text/markdown")) {
      setText("coding-workbench-note", "Change summary exported as Markdown.");
    }
  };

  const showWorkbenchProposal = (proposal) => {
    const box = byId("coding-workbench-result");
    if (!box || !proposal) return;
    clearNode(box);
    box.hidden = false;
    state.workbenchProposal = proposal;
    setError("coding-workbench-error", "");
    const pathName = String(proposal.path || "file");
    box.appendChild(make("strong", { text: (proposal.is_new ? "New file: " : "Change: ") + pathName }));
    if (proposal.summary) box.appendChild(make("p", { text: String(proposal.summary) }));
    if (proposal.task) box.appendChild(make("p", { className: "muted small", text: "Task: " + String(proposal.task) }));
    box.appendChild(renderProposalDiff(proposal));
    box.appendChild(
      make("div", { className: "button-row" }, [
        make("button", {
          type: "button",
          className: "button primary",
          text: "Apply change",
          on: { click: () => applyWorkbenchProposal(proposal.id, pathName) }
        }),
        make("button", {
          type: "button",
          className: "button secondary",
          text: "Reject",
          on: { click: () => rejectWorkbenchProposal(proposal.id) }
        })
      ])
    );
  };

  const renderCodingGit = (data) => {
    const info = data && typeof data === "object" ? data : {};
    state.codingGit = info;
    const statusBox = byId("coding-git-status");
    const commitsBox = byId("coding-git-commits");
    const diffBox = byId("coding-git-diff");
    setError("coding-git-error", "");
    if (diffBox) diffBox.hidden = true;
    if (!info.is_repo) {
      setText("coding-git-summary", "");
      setText("coding-git-note", String(info.message || "This coding folder is not a Git repository."));
      if (statusBox) {
        clearNode(statusBox);
        statusBox.appendChild(make("p", { className: "empty-note", text: "No Git repository found in the coding folder." }));
      }
      if (commitsBox) {
        clearNode(commitsBox);
        commitsBox.appendChild(make("p", { className: "empty-note", text: "No commits to show." }));
      }
      return;
    }
    const branch = String(info.branch || "HEAD");
    const changed = Array.isArray(info.status) ? info.status : [];
    setText("coding-git-summary", branch + " · " + (info.clean ? "clean" : changed.length + " changed"));
    setText("coding-git-note", info.clean ? "No local changes in this repository." : changed.length + " changed file" + (changed.length === 1 ? "" : "s") + " in this repository. Choose a file to read its diff.");
    if (statusBox) {
      clearNode(statusBox);
      if (!changed.length) statusBox.appendChild(make("p", { className: "empty-note", text: "Working tree is clean." }));
      changed.slice(0, 40).forEach((item) => {
        const path = String(item.path || "");
        const label = [item.index || item.status || "", item.working || "", item.kind || ""].filter(Boolean).join(" ").trim();
        statusBox.appendChild(make("div", { className: "list-item" }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: path || "Changed file" }),
            make("span", { className: "item-detail", text: [label, item.old_path ? "from " + String(item.old_path) : "", item.untracked ? "untracked" : ""].filter(Boolean).join(" · ") })
          ]),
          make("div", { className: "item-actions" }, [
            make("button", { type: "button", className: "button small secondary", text: "View diff", disabled: !path, on: { click: () => loadCodingGit(path) } })
          ])
        ]));
      });
    }
    if (commitsBox) {
      clearNode(commitsBox);
      const commits = Array.isArray(info.commits) ? info.commits : [];
      if (!commits.length) commitsBox.appendChild(make("p", { className: "empty-note", text: "No commits yet." }));
      commits.forEach((commit) => {
        commitsBox.appendChild(make("div", { className: "list-item" }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: String(commit.subject || "(no subject)") }),
            make("span", { className: "item-detail", text: [String(commit.hash || ""), String(commit.date || "")].filter(Boolean).join(" · ") })
          ])
        ]));
      });
    }
    if (diffBox && info.diff_path) {
      const lines = ["File: " + String(info.diff_path)];
      if (info.diff_untracked) lines.push("Untracked preview:");
      if (info.diff_error) lines.push(String(info.diff_error));
      lines.push(String(info.diff || "No text differences are shown for this file."));
      if (info.diff_truncated) lines.push("[diff truncated]");
      diffBox.textContent = lines.join("\n");
      diffBox.hidden = false;
    }
  };

  const loadCodingGit = async (path) => {
    setError("coding-git-error", "");
    const button = byId("coding-git-refresh");
    if (button) setBusy(button, true, "Reading…", "Refresh Git view");
    try {
      const query = path ? "?path=" + encodeURIComponent(String(path)) : "";
      renderCodingGit(await request("/api/coding/git" + query, { timeout: 30000 }));
      if (path) setText("coding-git-note", "Read-only diff for " + String(path) + ". OffGrid did not change any file.");
    } catch (error) {
      setError("coding-git-error", friendlyApiError(error, "The Git view could not load."));
    } finally {
      if (button) setBusy(button, false, "Reading…", "Refresh Git view");
    }
  };

  const loadCoding = async () => {
    setError("coding-error", "");
    const data = await request("/api/coding", { timeout: 30000 });
    renderCoding(data);
    try {
      await loadCodingGit();
    } catch (ignored) { /* Git view is an optional extra */ }
  };

  const proposeWorkbenchChange = async (event) => {
    event.preventDefault();
    setError("coding-workbench-error", "");
    setText("coding-workbench-note", "");
    const task = byId("coding-workbench-task") ? byId("coding-workbench-task").value.trim() : "";
    const target = byId("coding-workbench-target") ? byId("coding-workbench-target").value.trim() : "";
    if (!task) {
      setError("coding-workbench-error", "Describe the change you want first.");
      return;
    }
    const form = byId("coding-workbench-form");
    const submit = form ? form.querySelector("button[type=submit]") : null;
    const resultBox = byId("coding-workbench-result");
    if (resultBox) resultBox.hidden = true;
    setBusy(submit, true, "Proposing…", "Propose change");
    setText("coding-workbench-note", "Asking the local model for a preview. Nothing is written yet…");
    try {
      const body = target ? { task, target } : { task };
      const data = await request("/api/coding/workbench/propose", { method: "POST", body, timeout: 300000 });
      setText("coding-workbench-note", "Proposal ready. Review the change before applying.");
      await loadCoding();
      showWorkbenchProposal(data);
    } catch (error) {
      setText("coding-workbench-note", "");
      setError("coding-workbench-error", friendlyApiError(error, "The coding workbench could not make a proposal."));
    } finally {
      setBusy(submit, false, "Proposing…", "Propose change");
    }
  };

  const hintWorkbench = async () => {
    setError("coding-workbench-error", "");
    setText("coding-workbench-note", "");
    const task = byId("coding-workbench-task") ? byId("coding-workbench-task").value.trim() : "";
    if (!task) {
      setError("coding-workbench-error", "Describe the task or problem first.");
      return;
    }
    const button = byId("coding-workbench-hint");
    setBusy(button, true, "Thinking…", "Hint only");
    try {
      const data = await request("/api/coding/workbench/hint", { method: "POST", body: { task }, timeout: 180000 });
      const box = byId("coding-workbench-result");
      if (box) {
        clearNode(box);
        box.hidden = false;
        box.appendChild(make("strong", { text: "Hint only — no files changed" }));
        box.appendChild(make("pre", { text: String(data.guidance || data.content || "No hints were returned.") }));
      }
      state.workbenchProposal = null;
      setText("coding-workbench-note", "Hint only. No files were changed.");
    } catch (error) {
      setError("coding-workbench-error", friendlyApiError(error, "The hint could not be generated."));
    } finally {
      setBusy(button, false, "Thinking…", "Hint only");
    }
  };

  const applyWorkbenchProposal = async (proposalId, pathName) => {
    if (!proposalId) return;
    if (!window.confirm("Apply this change to “" + String(pathName || "file") + "”? You can undo it after.")) return;
    setError("coding-workbench-error", "");
    try {
      const data = await request("/api/coding/workbench/apply", { method: "POST", body: { id: proposalId, confirm: true }, timeout: 60000 });
      toast("Change applied to " + String(pathName || "file") + ".");
      const box = byId("coding-workbench-result");
      if (box) box.hidden = true;
      state.workbenchProposal = null;
      setText("coding-workbench-note", "Applied change to " + String(data.path || pathName || "file") + ". Use Undo last change to restore it.");
      if (byId("coding-workbench-task")) byId("coding-workbench-task").value = "";
      await loadCoding();
    } catch (error) {
      setError("coding-workbench-error", friendlyApiError(error, "The change could not be applied."));
    }
  };

  const rejectWorkbenchProposal = async (proposalId) => {
    if (!proposalId) return;
    setError("coding-workbench-error", "");
    try {
      await request("/api/coding/workbench/reject", { method: "POST", body: { id: proposalId }, timeout: 30000 });
      toast("Proposal rejected. No files changed.");
      if (state.workbenchProposal && state.workbenchProposal.id === proposalId) {
        const box = byId("coding-workbench-result");
        if (box) box.hidden = true;
        state.workbenchProposal = null;
      }
      setText("coding-workbench-note", "Proposal rejected. No files changed.");
      await loadCoding();
    } catch (error) {
      setError("coding-workbench-error", friendlyApiError(error, "The proposal could not be rejected."));
    }
  };

  const undoWorkbench = async () => {
    if (!window.confirm("Undo the most recent applied change? This restores the file only if it has not changed since.")) return;
    setError("coding-workbench-error", "");
    const button = byId("coding-workbench-undo-btn");
    setBusy(button, true, "Undoing…", "Undo last change");
    try {
      const data = await request("/api/coding/workbench/undo", { method: "POST", body: { confirm: true }, timeout: 60000 });
      toast(data.removed_new_file ? "New file removed." : "Change undone.");
      setText("coding-workbench-note", "Undid the last change to " + String(data.path || "file") + ".");
      await loadCoding();
    } catch (error) {
      setError("coding-workbench-error", friendlyApiError(error, "The change could not be undone."));
    } finally {
      setBusy(button, false, "Undoing…", "Undo last change");
      const workbench = state.coding && state.coding.workbench ? state.coding.workbench : {};
      const remaining = Array.isArray(workbench.undo) ? workbench.undo.length : 0;
      if (button) button.disabled = !remaining;
    }
  };

  const runWorkbenchCheck = async (event) => {
    event.preventDefault();
    setError("coding-workbench-error", "");
    setText("coding-workbench-check-note", "Running allowed tests…");
    const target = byId("coding-workbench-check-target") ? byId("coding-workbench-check-target").value.trim() || "." : ".";
    const mode = byId("coding-workbench-check-mode") ? byId("coding-workbench-check-mode").value : "unittest";
    const form = byId("coding-workbench-check-form");
    const submit = form ? form.querySelector("button[type=submit]") : null;
    const pre = byId("coding-workbench-check-result");
    setBusy(submit, true, "Running…", "Run tests");
    try {
      const data = await request("/api/coding/workbench/check", { method: "POST", body: { target, mode }, timeout: 150000 });
      const result = data.result && typeof data.result === "object" ? data.result : {};
      const header = [
        data.passed ? "Tests passed" : "Tests failed",
        result.returncode !== undefined ? "exit " + result.returncode : "",
        result.duration_seconds !== undefined ? formatNumber(result.duration_seconds, 1) + " s" : "",
        result.timed_out ? "timed out" : "",
        result.truncated ? "output shortened" : ""
      ].filter(Boolean).join(" · ");
      if (pre) {
        pre.textContent = header + (result.output ? "\n\n" + String(result.output) : "\n\n(no output)");
        pre.hidden = false;
      }
      setText("coding-workbench-check-note", header);
    } catch (error) {
      setText("coding-workbench-check-note", "");
      setError("coding-workbench-error", friendlyApiError(error, "The test check could not run."));
    } finally {
      setBusy(submit, false, "Running…", "Run tests");
    }
  };

  const bindCoding = () => {
    const refresh = byId("coding-refresh");
    if (refresh) refresh.addEventListener("click", () => loadCoding().catch((error) => setError("coding-error", friendlyApiError(error, "Coding workspace could not load."))));
    const createForm = byId("coding-create-form");
    if (createForm) createForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("coding-error", "");
      setText("coding-create-note", "");
      const name = byId("coding-project-name") ? byId("coding-project-name").value.trim() : "";
      const template = byId("coding-project-template") ? byId("coding-project-template").value : "blank";
      if (!name) {
        setError("coding-error", "Enter a project name first.");
        return;
      }
      try {
        const data = await request("/api/coding/create", { method: "POST", body: { name, template }, timeout: 30000 });
        const created = data.path || data.project || name;
        setText("coding-create-note", "Created project at " + created + ".");
        if (byId("coding-project-name")) byId("coding-project-name").value = "";
        await loadCoding();
      } catch (error) {
        setError("coding-error", friendlyApiError(error, "The project could not be created."));
      }
    });
    const readForm = byId("coding-read-form");
    if (readForm) readForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const path = byId("coding-file-path") ? byId("coding-file-path").value.trim() : "";
      await openCodingFile(path);
    });
    const fileNew = byId("coding-file-new");
    if (fileNew) fileNew.addEventListener("click", createCodingFile);
    const fileRename = byId("coding-file-rename");
    if (fileRename) fileRename.addEventListener("click", renameCodingFile);
    const fileDelete = byId("coding-file-delete");
    if (fileDelete) fileDelete.addEventListener("click", deleteCodingFile);
    const saveBtn = byId("coding-save");
    if (saveBtn) saveBtn.addEventListener("click", async () => {
      setError("coding-error", "");
      const path = byId("coding-file-path") ? byId("coding-file-path").value.trim() : "";
      const content = byId("coding-editor") ? byId("coding-editor").value : "";
      if (!path) {
        setError("coding-error", "Open a file before saving.");
        return;
      }
      if (!state.codingOpenPath || path !== state.codingOpenPath) {
        setError("coding-error", "Open this file before saving; the path changed since the last open.");
        return;
      }
      if (!window.confirm("Save changes to “" + path + "” in this local workspace?")) return;
      setBusy(saveBtn, true, "Saving…", "Save file");
      try {
        await request("/api/coding/write", {
          method: "POST",
          body: { path, content, confirm: true },
          timeout: 30000
        });
        setText("coding-save-note", "Saved " + path + ".");
        toast("File saved locally.");
        await loadCoding();
      } catch (error) {
        setError("coding-error", friendlyApiError(error, "The file could not be saved."));
      } finally {
        setBusy(saveBtn, false, "Saving…", "Save file");
      }
    });
    const runForm = byId("coding-run-form");
    if (runForm) runForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("coding-error", "");
      setText("coding-run-note", "");
      const task = byId("coding-task") ? byId("coding-task").value.trim() : "";
      if (!task) {
        setError("coding-error", "Describe the coding task first.");
        return;
      }
      const useAi = Boolean(byId("coding-use-ai") && byId("coding-use-ai").checked);
      const submit = runForm.querySelector("button[type=submit]");
      const resultBox = byId("coding-run-result");
      setBusy(submit, true, "Running…", "Run task");
      setText("coding-run-note", useAi ? "Running with the embedded model on demand. It starts only if needed…" : "Running local task…");
      if (resultBox) resultBox.hidden = true;
      try {
        const data = await request("/api/coding/run", {
          method: "POST",
          body: { task, use_ai: useAi },
          timeout: 600000
        });
        const content = data.content || data.summary || data.message || "Task finished.";
        if (resultBox) {
          clearNode(resultBox);
          resultBox.hidden = false;
          resultBox.appendChild(make("strong", { text: data.ok === false ? "Task did not finish" : "Local run result" }));
          resultBox.appendChild(make("pre", { text: String(content) }));
          if (data.meta && data.meta.changed && data.meta.changed.length) {
            resultBox.appendChild(make("p", { text: "Changed files: " + data.meta.changed.join(", ") }));
          }
        }
        setText("coding-run-note", "Task finished. Check the result and files before trusting changes.");
        await loadCoding();
      } catch (error) {
        setText("coding-run-note", "");
        setError("coding-error", friendlyApiError(error, "The coding task could not run."));
      } finally {
        setBusy(submit, false, "Running…", "Run task");
      }
    });
    const workbenchForm = byId("coding-workbench-form");
    if (workbenchForm) workbenchForm.addEventListener("submit", proposeWorkbenchChange);
    const hintBtn = byId("coding-workbench-hint");
    if (hintBtn) hintBtn.addEventListener("click", hintWorkbench);
    const undoBtn = byId("coding-workbench-undo-btn");
    if (undoBtn) undoBtn.addEventListener("click", undoWorkbench);
    const checkForm = byId("coding-workbench-check-form");
    if (checkForm) checkForm.addEventListener("submit", runWorkbenchCheck);
    const exportBtn = byId("coding-workbench-export");
    if (exportBtn) exportBtn.addEventListener("click", exportWorkbenchSummary);
    const gitRefresh = byId("coding-git-refresh");
    if (gitRefresh) gitRefresh.addEventListener("click", () => loadCodingGit());
  };
