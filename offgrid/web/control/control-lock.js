/* OffGrid Command Center: optional private notes and chat lock. */
"use strict";

  /* ---------------------------------------------------------------- */
  /* Private lock panel, idle refresh and lock overlay               */
  /* ---------------------------------------------------------------- */

  const lockOverlay = () => byId("lock-overlay");
  const lockReasonLabels = {
    manual: "manual lock",
    idle: "idle timeout",
    page_close: "page closed",
    restart: "Command Center restart"
  };
  const lockHistoryText = (info) => {
    const at = String((info && info.last_locked_at) || "");
    const reason = String((info && info.last_lock_reason) || "");
    const label = lockReasonLabels[reason] || "";
    if (at) return "Last locked " + formatTime(at) + (label ? " (" + label + ")" : "") + ".";
    if (label) return "Last locked (" + label + ").";
    return info && info.enabled ? "No lock event has been recorded yet." : "";
  };

  const showLockOverlay = () => {
    const overlay = lockOverlay();
    if (!overlay) return;
    overlay.hidden = false;
    const input = byId("lock-unlock-password");
    if (input && typeof input.focus === "function") {
      try { input.focus(); } catch (ignored) { /* focus is optional */ }
    }
  };

  const hideLockOverlay = () => {
    const overlay = lockOverlay();
    if (!overlay) return;
    overlay.hidden = true;
    const active = document.activeElement;
    if (active && typeof overlay.contains === "function" && overlay.contains(active) && typeof active.blur === "function") active.blur();
    const input = byId("lock-unlock-password");
    if (input) input.value = "";
  };

  const renderLockStatus = (data) => {
    const info = data && typeof data === "object" ? data : {};
    const previous = state.lock && typeof state.lock === "object" ? state.lock : null;
    const enabled = Boolean(info.enabled);
    const locked = Boolean(info.locked);
    const changed = Boolean(previous) && (Boolean(previous.enabled) !== enabled || Boolean(previous.locked) !== locked);
    state.lock = info;
    if (changed && typeof resetFieldPacketCaches === "function") resetFieldPacketCaches();
    let line = "Private notes and chat lock is off.";
    if (enabled && locked) line = "Private notes and chats are locked. Unlock with your password.";
    else if (enabled) line = "Private lock is on. It locks after " + String(info.idle_minutes || 15) + " idle minute(s)" + (info.lock_on_close ? " and when this page closes." : ".");
    setText("lock-status", line);
    setText("lock-history", lockHistoryText(info));
    const overlayMeta = byId("lock-overlay-meta");
    if (overlayMeta) {
      const overlayText = locked ? lockHistoryText(info) : "";
      setText("lock-overlay-meta", overlayText);
      overlayMeta.hidden = !overlayText;
    }
    const idle = byId("lock-idle");
    if (idle && idle !== document.activeElement) idle.value = String(info.idle_minutes || 15);
    const onClose = byId("lock-on-close");
    if (onClose && onClose !== document.activeElement) onClose.checked = info.lock_on_close !== false;
    const nowButton = byId("lock-now");
    if (nowButton) nowButton.disabled = !enabled || locked;
    const disableButton = byId("lock-disable");
    if (disableButton) disableButton.disabled = !enabled || locked;
    if (locked) showLockOverlay();
    else hideLockOverlay();
  };

  const refreshLockStatus = async () => {
    const data = await request("/api/lock/status", { timeout: 30000 });
    renderLockStatus(data);
    return data;
  };

  const setupLock = async (event) => {
    if (event && event.preventDefault) event.preventDefault();
    setError("lock-error", "");
    const password = String((byId("lock-password") && byId("lock-password").value) || "");
    const confirm = String((byId("lock-confirm") && byId("lock-confirm").value) || "");
    const current = String((byId("lock-current") && byId("lock-current").value) || "");
    const idle = Math.round(Number(byId("lock-idle") ? byId("lock-idle").value : 15));
    const lockOnClose = Boolean(byId("lock-on-close") && byId("lock-on-close").checked);
    const button = byId("lock-enable");
    setBusy(button, true, "Saving…", "Set lock password");
    try {
      const data = await request("/api/lock/setup", {
        method: "POST",
        body: {
          password,
          confirm_password: confirm,
          idle_minutes: idle,
          lock_on_close: lockOnClose,
          current_password: current
        },
        timeout: 120000
      });
      ["lock-password", "lock-confirm", "lock-current"].forEach((id) => {
        const field = byId(id);
        if (field) field.value = "";
      });
      renderLockStatus(data);
      setText("lock-status", "Private lock is set. There is no password recovery; keep this password safe.");
      toast("Private lock saved.");
    } catch (error) {
      setError("lock-error", friendlyApiError(error, "The private lock could not be saved."));
    } finally {
      setBusy(button, false, "Saving…", "Set lock password");
    }
  };

  const lockNow = async () => {
    setError("lock-error", "");
    setText("lock-status", "Locking private notes and chats…");
    const current = String((byId("lock-current") && byId("lock-current").value) || "");
    const button = byId("lock-now");
    setBusy(button, true, "Locking…", "Lock now");
    try {
      const data = await request("/api/lock/lock", { method: "POST", body: { password: current, reason: "manual" }, timeout: 120000 });
      const currentField = byId("lock-current");
      if (currentField) currentField.value = "";
      renderLockStatus(data);
      if (data && data.locked) toast("Private notes and chats locked.");
      else setText("lock-status", "Enter your lock password in the current password field, then choose Lock now.");
    } catch (error) {
      setError("lock-error", friendlyApiError(error, "Private notes and chats could not be locked."));
      refreshLockStatus().catch(() => {});
    } finally {
      setBusy(button, false, "Locking…", "Lock now");
    }
  };

  const disableLock = async () => {
    setError("lock-error", "");
    const current = String((byId("lock-current") && byId("lock-current").value) || "");
    if (!current) {
      setError("lock-error", "Enter the current lock password in the current password field before turning off the lock.");
      return;
    }
    if (!window.confirm("Turn off the private lock and leave notes and chats unlocked in local files?")) return;
    const button = byId("lock-disable");
    setBusy(button, true, "Turning off…", "Turn off lock");
    try {
      const data = await request("/api/lock/disable", { method: "POST", body: { password: current }, timeout: 120000 });
      const currentField = byId("lock-current");
      if (currentField) currentField.value = "";
      renderLockStatus(data);
      toast("Private lock turned off.");
    } catch (error) {
      setError("lock-error", friendlyApiError(error, "The private lock could not be turned off."));
    } finally {
      setBusy(button, false, "Turning off…", "Turn off lock");
    }
  };

  const unlockPrivateFiles = async (event) => {
    if (event && event.preventDefault) event.preventDefault();
    setError("lock-unlock-error", "");
    const input = byId("lock-unlock-password");
    const password = String((input && input.value) || "");
    const submit = document.querySelector("#lock-unlock-form button[type=submit]");
    if (submit) setBusy(submit, true, "Unlocking…", "Unlock");
    try {
      const data = await request("/api/lock/unlock", { method: "POST", body: { password }, timeout: 120000 });
      renderLockStatus(data);
      if (input) input.value = "";
      setError("lock-error", "");
      toast("Private notes and chats unlocked.");
      if (typeof loadInitial === "function") loadInitial().catch(() => {});
    } catch (error) {
      setError("lock-unlock-error", friendlyApiError(error, "The lock password is not correct."));
    } finally {
      if (submit) setBusy(submit, false, "Unlocking…", "Unlock");
    }
  };

  const lockOnPageHide = () => {
    const info = state.lock && typeof state.lock === "object" ? state.lock : {};
    if (!info.enabled || info.locked || !info.lock_on_close) return;
    try {
      fetch("/api/lock/lock", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: "page_close" }),
        keepalive: true
      }).catch(() => {});
    } catch (ignored) { /* the next visit can still lock from the page */ }
  };

  const bindLock = () => {
    const form = byId("lock-form");
    if (form) form.addEventListener("submit", setupLock);
    const nowButton = byId("lock-now");
    if (nowButton) nowButton.addEventListener("click", lockNow);
    const disableButton = byId("lock-disable");
    if (disableButton) disableButton.addEventListener("click", disableLock);
    const unlockForm = byId("lock-unlock-form");
    if (unlockForm) unlockForm.addEventListener("submit", unlockPrivateFiles);
    if (window.addEventListener) window.addEventListener("pagehide", lockOnPageHide);
    const pollLockStatus = () => {
      if (typeof window.setTimeout !== "function") return;
      window.setTimeout(() => {
        const info = state.lock && typeof state.lock === "object" ? state.lock : null;
        const check = info && info.enabled && !info.locked
          ? refreshLockStatus().catch(() => {})
          : Promise.resolve();
        check.finally(pollLockStatus);
      }, 30000);
    };
    pollLockStatus();
  };
