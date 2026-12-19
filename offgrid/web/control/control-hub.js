/* OffGrid Command Center: hub and peers. */
"use strict";

  /* ---------------------------------------------------------------- */
  /* Hub                                                             */
  /* ---------------------------------------------------------------- */

  const renderListEmpty = (container, message) => {
    container.appendChild(make("p", { className: "empty-note", text: message }));
  };

  const hubGuardEventLabel = (event) => {
    if (typeof event === "string") return event;
    const value = event && typeof event === "object" ? event : {};
    return [value.kind || "event", value.reason || value.detail || "", value.at || value.time ? formatTime(value.at || value.time) : ""].filter(Boolean).join(" · ");
  };

  const hubDeviceActivity = (device) => {
    const stamp = device && (device.last_seen_at || device.last_active_at || device.seen_at || device.last_seen);
    if (!stamp) return "no activity recorded";
    const date = new Date(typeof stamp === "number" ? stamp * 1000 : stamp);
    if (Number.isNaN(date.getTime())) return "last active " + formatTime(stamp);
    const days = Math.floor((Date.now() - date.getTime()) / 86400000);
    if (days >= 7) return "last active " + formatTime(stamp) + " · not seen for " + days + " days";
    return "last active " + formatTime(stamp);
  };

  const renderHubGuardEvents = () => {
    const eventsBox = byId("hub-guard-events");
    // The hub overview returns at most 20 events; cap legacy payloads too.
    const events = (Array.isArray(state.hubGuardEvents) ? state.hubGuardEvents : []).slice(0, 20);
    const filter = String(state.hubGuardFilter || "").trim().toLowerCase();
    const labels = events.map((event) => String(hubGuardEventLabel(event)));
    const filtered = filter ? labels.filter((label) => label.toLowerCase().includes(filter)) : labels;
    setText("hub-guard-filter-note", events.length ? (filter ? filtered.length + " of " + events.length + " guard events shown." : events.length + " guard events.") : "");
    if (!eventsBox) return;
    clearNode(eventsBox);
    if (!events.length) {
      eventsBox.appendChild(make("li", { text: "No pause, resume or unavailable events have been recorded." }));
      return;
    }
    if (!filtered.length) {
      eventsBox.appendChild(make("li", { text: "No guard events match this filter." }));
      return;
    }
    filtered.forEach((label) => eventsBox.appendChild(make("li", { text: String(label) })));
  };

  const renderHub = (data) => {
    const hub = data || {};
    const studioUrl = hub.studio_url || hub.studio || "";
    setText("hub-studio-line", studioUrl ? "Local Studio: " + studioUrl : "Local hub state for this workspace.");
    const peersBox = byId("hub-peers");
    if (peersBox) {
      clearNode(peersBox);
      const fleet = hub.fleet || {};
      const peers = Array.isArray(fleet.peers) ? fleet.peers : Array.isArray(hub.peers) ? hub.peers : [];
      if (!peers.length) renderListEmpty(peersBox, "No LAN peers are registered.");
      peers.forEach((peer) => {
        const name = String(peer.name || peer.id || "peer");
        const hasMac = Boolean(peer.mac || peer.can_wake || peer.wake_available);
        const actions = [];
        if (hasMac) {
          actions.push(make("button", {
            type: "button",
            className: "button small secondary",
            text: "Wake",
            on: { click: () => wakePeer(name, peer) }
          }));
        }
        peersBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: name }),
              make("span", { className: "item-detail", text: [peer.url || "", peer.mac ? "MAC " + peer.mac : "", peer.awake !== undefined ? (peer.awake ? "awake" : "sleeping") : peer.reachable !== undefined ? (peer.reachable ? "reachable" : "unreachable") : ""].filter(Boolean).join(" · ") })
            ]),
            actions.length ? make("div", { className: "item-actions" }, actions) : null
          ])
        );
      });
    }
    const devicesBox = byId("hub-devices");
    if (devicesBox) {
      clearNode(devicesBox);
      const devices = (Array.isArray(hub.devices) ? hub.devices.slice() : []).sort((a, b) => {
        const aTime = new Date((a && (a.last_seen_at || a.updated_at || a.created_at)) || 0).getTime() || 0;
        const bTime = new Date((b && (b.last_seen_at || b.updated_at || b.created_at)) || 0).getTime() || 0;
        return bTime - aTime;
      });
      if (!devices.length) renderListEmpty(devicesBox, "No paired devices yet.");
      devices.forEach((device) => {
        const id = String(device.id || "");
        devicesBox.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(device.label || device.name || "Device") }),
              make("span", { className: "item-detail", text: [device.created_at ? "paired " + formatTime(device.created_at) : "", hubDeviceActivity(device)].filter(Boolean).join(" · ") || id })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", {
                type: "button",
                className: "button small danger",
                text: "Revoke",
                on: { click: () => revokeDevice(id, device) }
              })
            ])
          ])
        );
      });
    }
    const revokeAll = byId("hub-revoke-all");
    if (revokeAll) revokeAll.disabled = !(Array.isArray(hub.devices) && hub.devices.length);
    const guard = hub.guard || {};
    const events = Array.isArray(guard.recent) ? guard.recent : Array.isArray(hub.guard_events) ? hub.guard_events : [];
    state.hubGuardEvents = events;
    setText("hub-guard-last", eventText(guard.last_event) || guard.last_line || (events.length ? "" : "No guard events yet."));
    const filterInput = byId("hub-guard-filter");
    if (filterInput && filterInput.value !== state.hubGuardFilter) filterInput.value = state.hubGuardFilter || "";
    renderHubGuardEvents();
    const wall = hub.wall || {};
    const wallBits = [];
    if (wall.locked !== undefined) wallBits.push(wall.locked ? "Wall lock active" : "Wall unlocked");
    if (wall.pin_set !== undefined) wallBits.push(wall.pin_set ? "PIN set" : "No PIN set");
    setText("hub-wall-line", wallBits.join(" · "));
  };

  const loadHub = async () => {
    setError("hub-error", "");
    const data = await request("/api/hub");
    renderHub(data);
  };

  const wakePeer = async (name) => {
    setError("hub-error", "");
    try {
      const result = await request("/api/hub/fleet-wake", { method: "POST", body: { name }, timeout: 30000 });
      toast(result.ok === false ? (result.error || "Wake packet failed.") : "Wake packet sent to " + name + ".");
      await loadHub();
    } catch (error) {
      setError("hub-error", friendlyApiError(error, "The peer could not be woken."));
    }
  };

  const revokeDevice = async (id, device) => {
    if (!id) return;
    if (!window.confirm("Revoke paired device “" + String((device && device.label) || id) + "”? Other sessions stay signed in.")) return;
    setError("hub-error", "");
    try {
      await request("/api/hub/revoke", { method: "POST", body: { id } });
      toast("Device revoked.");
      await loadHub();
    } catch (error) {
      setError("hub-error", friendlyApiError(error, "That device could not be revoked."));
    }
  };

  const bindHub = () => {
    const refresh = byId("hub-refresh");
    if (refresh) refresh.addEventListener("click", () => loadHub().catch((error) => setError("hub-error", friendlyApiError(error, "Hub status could not load."))));
    const guardFilter = byId("hub-guard-filter");
    if (guardFilter) {
      const applyFilter = () => {
        state.hubGuardFilter = String(guardFilter.value || "");
        renderHubGuardEvents();
      };
      guardFilter.addEventListener("input", applyFilter);
      guardFilter.addEventListener("change", applyFilter);
    }
    const pairForm = byId("hub-pair-form");
    if (pairForm) pairForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("hub-error", "");
      const labelInput = byId("hub-pair-label");
      const label = labelInput ? labelInput.value.trim() : "";
      const button = pairForm.querySelector("button[type=submit]");
      setBusy(button, true, "Creating…", "Create pairing code");
      try {
        const data = await request("/api/hub/pair", { method: "POST", body: { label }, timeout: 30000 });
        const code = data.code || (data.pairing && data.pairing.code) || "";
        const result = byId("hub-pair-result");
        setText("hub-pair-code", code || "No code returned");
        let expiry = "Works once.";
        if (data.expires_at) expiry = "Expires " + formatTime(data.expires_at) + ".";
        else if (data.expires_in) expiry = "Expires in " + Math.round(Number(data.expires_in) / 60) + " minutes.";
        setText("hub-pair-expiry", expiry);
        if (result) result.hidden = false;
        if (labelInput) labelInput.value = "";
        await loadHub();
      } catch (error) {
        setError("hub-error", friendlyApiError(error, "A pairing code could not be created."));
      } finally {
        setBusy(button, false, "Creating…", "Create pairing code");
      }
    });
    const revokeAll = byId("hub-revoke-all");
    if (revokeAll) revokeAll.addEventListener("click", async () => {
      if (!window.confirm("Revoke all paired devices? They will all need new pairing codes, but owner sign-in stays.")) return;
      setError("hub-error", "");
      try {
        await request("/api/hub/revoke-all", { method: "POST", body: {} });
        toast("All paired devices revoked.");
        await loadHub();
      } catch (error) {
        setError("hub-error", friendlyApiError(error, "Paired devices could not be revoked."));
      }
    });
  };
