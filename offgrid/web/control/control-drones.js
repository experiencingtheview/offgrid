/* OffGrid Command Center: drones, drone agents, senses and AI auto-fly. */
"use strict";

  /* ---------------------------------------------------------------- */
  /* Drones                                                           */
  /* ---------------------------------------------------------------- */

  /* --- Drone fleet and missions: route picture, keep-out zones, live runs, practice scenarios --- */

  let autoflyBusy = false;
  let autoflyTimer = null;
  let autoflyRunId = "";
  let autoflyStopRequested = false;
  let autoflyTrigger = null;

  const droneById = (id) => {
    const payload = state.drones || {};
    const drones = Array.isArray(payload.drones) ? payload.drones : [];
    return drones.find((drone) => String(drone.id || "") === String(id || "")) || null;
  };

  const missionById = (id) => {
    const payload = state.drones || {};
    const missions = Array.isArray(payload.missions) ? payload.missions : [];
    return missions.find((mission) => String(mission.id || mission.mission_id || "") === String(id || "")) || null;
  };

  const validDronePoint = (value) => Boolean(value && typeof value === "object" && Number.isFinite(Number(value.lat)) && Number.isFinite(Number(value.lon)));

  const renderRoutePicture = (mission, drone, stops) => {
    const missionData = mission && typeof mission === "object" ? mission : {};
    const droneData = drone && typeof drone === "object" ? drone : {};
    const fenceRaw = missionData.geofence && typeof missionData.geofence === "object"
      ? missionData.geofence
      : (droneData.geofence && typeof droneData.geofence === "object" ? droneData.geofence : null);
    const fence = fenceRaw && validDronePoint(fenceRaw.center) && Number.isFinite(Number(fenceRaw.radius_m)) && Number(fenceRaw.radius_m) > 0
      ? { center: { lat: Number(fenceRaw.center.lat), lon: Number(fenceRaw.center.lon) }, radius_m: Number(fenceRaw.radius_m) }
      : null;
    const waypoints = (Array.isArray(missionData.waypoints) ? missionData.waypoints : [])
      .filter(validDronePoint)
      .map((point) => ({ lat: Number(point.lat), lon: Number(point.lon) }));
    const zones = (Array.isArray(droneData.keep_out) ? droneData.keep_out : [])
      .filter((zone) => validDronePoint(zone) && Number.isFinite(Number(zone.radius_m)) && Number(zone.radius_m) > 0)
      .map((zone) => ({ name: String(zone.name || "Keep-out zone"), lat: Number(zone.lat), lon: Number(zone.lon), radius_m: Number(zone.radius_m) }));
    const stopPoints = (Array.isArray(stops) ? stops : [])
      .filter(validDronePoint)
      .map((stop) => ({ lat: Number(stop.lat), lon: Number(stop.lon), label: String(stop.label || "Stop") }));
    if (!fence && !waypoints.length && !zones.length) return null;
    const origin = fence ? fence.center : waypoints[0];
    const cosLat = Math.cos(origin.lat * Math.PI / 180);
    const toXY = (lat, lon) => ({ x: (lon - origin.lon) * 111320 * cosLat, y: (lat - origin.lat) * 110540 });
    const xs = [];
    const ys = [];
    const addBounds = (x, y, pad) => { xs.push(x - pad, x + pad); ys.push(y - pad, y + pad); };
    addBounds(0, 0, 0);
    if (fence) addBounds(0, 0, fence.radius_m);
    zones.forEach((zone) => { const point = toXY(zone.lat, zone.lon); addBounds(point.x, point.y, zone.radius_m); });
    waypoints.forEach((point) => { const xy = toXY(point.lat, point.lon); addBounds(xy.x, xy.y, 0); });
    stopPoints.forEach((point) => { const xy = toXY(point.lat, point.lon); addBounds(xy.x, xy.y, 0); });
    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    const minY = Math.min(...ys);
    const maxY = Math.max(...ys);
    const width = 320;
    const height = 210;
    const pad = 16;
    const spanX = Math.max(1, maxX - minX);
    const spanY = Math.max(1, maxY - minY);
    const scale = Math.min((width - pad * 2) / spanX, (height - pad * 2) / spanY);
    const offsetX = ((width - pad * 2) - spanX * scale) / 2;
    const offsetY = ((height - pad * 2) - spanY * scale) / 2;
    const mapX = (x) => pad + (x - minX) * scale + offsetX;
    const mapY = (y) => height - pad - (y - minY) * scale - offsetY;
    const home = { x: mapX(0), y: mapY(0) };
    const svgNS = ["http:", "", "www.w3.org", "2000", "svg"].join("/");
    const svgNode = (tag, attrs, text) => {
      const node = typeof document.createElementNS === "function"
        ? document.createElementNS(svgNS, tag)
        : document.createElement(tag);
      Object.entries(attrs || {}).forEach(([name, value]) => node.setAttribute(name, String(value)));
      if (text !== undefined && text !== null) node.textContent = String(text);
      return node;
    };
    const svg = svgNode("svg", { viewBox: "0 0 " + width + " " + height, role: "presentation", focusable: "false" });
    svg.appendChild(svgNode("rect", { x: 0, y: 0, width, height, rx: 8, fill: "#0d1319" }));
    if (fence) {
      svg.appendChild(svgNode("circle", { cx: home.x.toFixed(1), cy: home.y.toFixed(1), r: (fence.radius_m * scale).toFixed(1), fill: "rgba(223, 186, 106, 0.06)", stroke: "#dfba6a", "stroke-width": "1.5", "stroke-dasharray": "5 3" }));
    }
    zones.forEach((zone) => {
      const point = toXY(zone.lat, zone.lon);
      const cx = mapX(point.x).toFixed(1);
      const cy = mapY(point.y).toFixed(1);
      const radiusPx = Math.max(2, zone.radius_m * scale).toFixed(1);
      svg.appendChild(svgNode("circle", { cx, cy, r: radiusPx, fill: "rgba(229, 123, 123, 0.14)", stroke: "#e57b7b", "stroke-width": "1.3" }));
      svg.appendChild(svgNode("text", { x: cx, y: (Number(cy) - Number(radiusPx) - 3).toFixed(1), "text-anchor": "middle", "font-size": "9", fill: "#ffcaca" }, zone.name));
    });
    const routePoints = [home];
    waypoints.forEach((point) => { const xy = toXY(point.lat, point.lon); routePoints.push({ x: mapX(xy.x), y: mapY(xy.y) }); });
    routePoints.push(home);
    if (waypoints.length) {
      svg.appendChild(svgNode("polyline", { points: routePoints.map((point) => point.x.toFixed(1) + "," + point.y.toFixed(1)).join(" "), fill: "none", stroke: "#7dc8a7", "stroke-width": "2", "stroke-linejoin": "round" }));
    }
    svg.appendChild(svgNode("circle", { cx: home.x.toFixed(1), cy: home.y.toFixed(1), r: "4", fill: "#eba36a" }));
    svg.appendChild(svgNode("text", { x: (home.x + 6).toFixed(1), y: (home.y + 3).toFixed(1), "font-size": "9", fill: "#eba36a" }, "Home"));
    waypoints.forEach((point, index) => {
      const xy = toXY(point.lat, point.lon);
      const px = mapX(xy.x).toFixed(1);
      const py = mapY(xy.y).toFixed(1);
      svg.appendChild(svgNode("circle", { cx: px, cy: py, r: "5.5", fill: "#141a21", stroke: "#84b6e6", "stroke-width": "1.6" }));
      svg.appendChild(svgNode("text", { x: px, y: (Number(py) + 3).toFixed(1), "text-anchor": "middle", "font-size": "8.5", fill: "#e7edf3" }, index + 1));
    });
    stopPoints.forEach((stop) => {
      const xy = toXY(stop.lat, stop.lon);
      const px = mapX(xy.x).toFixed(1);
      const py = mapY(xy.y).toFixed(1);
      svg.appendChild(svgNode("rect", { x: (Number(px) - 4).toFixed(1), y: (Number(py) - 4).toFixed(1), width: "8", height: "8", fill: "#e57b7b", stroke: "#141a21", "stroke-width": "1" }));
      svg.appendChild(svgNode("text", { x: (Number(px) + 7).toFixed(1), y: (Number(py) + 3).toFixed(1), "font-size": "9", fill: "#ffcaca" }, stop.label));
    });
    const wrap = make("div", { className: "route-picture" });
    wrap.setAttribute("role", "img");
    wrap.setAttribute("aria-label", "Route picture: geofence, home point, waypoints, keep-out zones, and stops");
    wrap.appendChild(svg);
    const legend = ["Fence", "Home", "Route", "Waypoints"];
    if (zones.length) legend.push("Keep-out zones");
    if (stopPoints.length) legend.push("Stops");
    wrap.appendChild(make("p", { className: "muted small route-legend", text: "Offline route picture: " + legend.join(" · ") + ". Not a map." }));
    return wrap;
  };

  const currentKeepOutDrone = () => {
    const select = byId("keepout-drone");
    return droneById(select ? select.value : "");
  };

  const renderKeepOut = () => {
    const payload = state.drones || {};
    const drones = Array.isArray(payload.drones) ? payload.drones : [];
    const select = byId("keepout-drone");
    if (select) {
      const current = select.value;
      clearNode(select);
      drones.forEach((drone) => {
        select.appendChild(make("option", { value: String(drone.id || ""), text: String(drone.name || drone.id || "Drone") }));
      });
      if (current && drones.some((drone) => String(drone.id || "") === current)) select.value = current;
      else if (drones.length) select.value = String(drones[0].id || "");
    }
    const drone = currentKeepOutDrone();
    const zones = drone && Array.isArray(drone.keep_out) ? drone.keep_out : [];
    const list = byId("keepout-list");
    if (list) {
      clearNode(list);
      if (!drone) renderListEmpty(list, "Add a drone to set keep-out zones.");
      else if (!zones.length) renderListEmpty(list, "No keep-out zones on this drone.");
      zones.forEach((zone) => {
        list.appendChild(
          make("div", { className: "list-item" }, [
            make("div", { className: "item-main" }, [
              make("strong", { text: String(zone.name || "Keep-out zone") }),
              make("span", { className: "item-detail", text: "radius " + formatNumber(zone.radius_m, 0) + " m · lat " + formatNumber(zone.lat, 5) + ", lon " + formatNumber(zone.lon, 5) })
            ]),
            make("div", { className: "item-actions" }, [
              make("button", { type: "button", className: "button small danger", text: "Remove", on: { click: () => removeKeepOutZone(String(zone.id || ""), String(zone.name || "this zone")) } })
            ])
          ])
        );
      });
    }
    if (byId("keepout-person-rule")) byId("keepout-person-rule").checked = Boolean(drone && drone.person_rule);
    setText("keepout-note", drone ? (drone.person_rule ? "Person rule is on: this drone keeps back when a sense reports a person." : "Person rule is off for this drone.") : "");
  };

  const updateKeepOut = async (drone, zones, message) => {
    if (!drone) return false;
    setError("keepout-error", "");
    try {
      await request("/api/drones/update", { method: "POST", body: { id: String(drone.id || ""), keep_out: zones }, timeout: 30000 });
      toast(message);
      await loadDrones();
      return true;
    } catch (error) {
      setError("keepout-error", friendlyApiError(error, "The keep-out zones could not be saved."));
      return false;
    }
  };

  const addKeepOutZone = async (event) => {
    event.preventDefault();
    setError("keepout-error", "");
    const drone = currentKeepOutDrone();
    if (!drone) {
      setError("keepout-error", "Add and select a drone first.");
      return;
    }
    const name = byId("keepout-name") ? byId("keepout-name").value.trim() : "";
    const lat = Number(byId("keepout-lat") ? byId("keepout-lat").value : "");
    const lon = Number(byId("keepout-lon") ? byId("keepout-lon").value : "");
    const radius = Number(byId("keepout-radius") ? byId("keepout-radius").value : "");
    if (!Number.isFinite(lat) || lat < -90 || lat > 90 || !Number.isFinite(lon) || lon < -180 || lon > 180) {
      setError("keepout-error", "Enter a valid centre latitude and longitude.");
      return;
    }
    if (!Number.isFinite(radius) || radius < 5 || radius > 500) {
      setError("keepout-error", "Enter a radius from 5 to 500 metres.");
      return;
    }
    const existing = Array.isArray(drone.keep_out) ? drone.keep_out : [];
    if (existing.length >= 8) {
      setError("keepout-error", "A drone can have at most 8 keep-out zones.");
      return;
    }
    const zones = existing.map((zone) => ({ id: zone.id, name: zone.name, lat: zone.lat, lon: zone.lon, radius_m: zone.radius_m }));
    zones.push({ name: name || "Keep-out zone", lat, lon, radius_m: radius });
    const saved = await updateKeepOut(drone, zones, "Keep-out zone added.");
    if (saved) {
      if (byId("keepout-name")) byId("keepout-name").value = "";
      if (byId("keepout-lat")) byId("keepout-lat").value = "";
      if (byId("keepout-lon")) byId("keepout-lon").value = "";
    }
  };

  const removeKeepOutZone = async (zoneId, name) => {
    const drone = currentKeepOutDrone();
    if (!drone || !zoneId) return;
    if (!window.confirm("Remove keep-out zone “" + String(name || "this zone") + "”?")) return;
    const zones = (Array.isArray(drone.keep_out) ? drone.keep_out : [])
      .filter((zone) => String(zone.id || "") !== zoneId)
      .map((zone) => ({ id: zone.id, name: zone.name, lat: zone.lat, lon: zone.lon, radius_m: zone.radius_m }));
    await updateKeepOut(drone, zones, "Keep-out zone removed.");
  };

  const savePersonRule = async () => {
    const drone = currentKeepOutDrone();
    if (!drone) {
      setError("keepout-error", "Add and select a drone first.");
      return;
    }
    setError("keepout-error", "");
    const wanted = Boolean(byId("keepout-person-rule") && byId("keepout-person-rule").checked);
    const button = byId("keepout-person-save");
    setBusy(button, true, "Saving…", "Save person rule");
    try {
      await request("/api/drones/update", { method: "POST", body: { id: String(drone.id || ""), person_rule: wanted }, timeout: 30000 });
      toast(wanted ? "Person rule on: the drone will keep back from people." : "Person rule off.");
      await loadDrones();
    } catch (error) {
      setError("keepout-error", friendlyApiError(error, "The person rule could not be saved."));
    } finally {
      setBusy(button, false, "Saving…", "Save person rule");
    }
  };

  const runPracticeScenarios = async () => {
    const button = byId("drones-run-scenarios");
    setError("drones-scenarios-error", "");
    const box = byId("drones-scenarios-result");
    if (box) {
      clearNode(box);
      box.hidden = true;
    }
    setBusy(button, true, "Running…", "Run practice scenarios");
    try {
      const data = await request("/api/drones/scenarios/run", { method: "POST", body: {}, timeout: 120000 });
      const scenarios = Array.isArray(data && data.scenarios) ? data.scenarios : [];
      const passed = Number(data && data.passed) || 0;
      const total = Number(data && data.total) || scenarios.length;
      if (box) {
        clearNode(box);
        box.hidden = false;
        box.appendChild(make("strong", { text: "Practice scenarios: " + String(passed) + " of " + String(total) + " passed." }));
        scenarios.forEach((item) => {
          box.appendChild(make("p", {
            className: item && item.passed ? "muted small" : "error",
            text: (item && item.passed ? "PASS " : "FAIL ") + String((item && (item.title || item.id)) || "Scenario") + (item && item.detail ? " — " + String(item.detail) : "")
          }));
        });
        if (typeof box.scrollIntoView === "function") {
          try { box.scrollIntoView({ behavior: "smooth", block: "nearest" }); } catch (ignored) { /* ignore */ }
        }
      }
      toast(total > 0 && passed === total ? "All practice scenarios passed." : "Some practice scenarios failed. Check the results.");
    } catch (error) {
      setError("drones-scenarios-error", friendlyApiError(error, "The practice scenarios could not run."));
    } finally {
      setBusy(button, false, "Running…", "Run practice scenarios");
    }
  };

  const autoflyStepLine = (step) => {
    if (!step || typeof step !== "object") return "";
    const parts = [String(step.action || "step")];
    if (step.stop) parts.push(String(step.stop));
    if (step.battery_percent !== undefined) parts.push("battery " + formatNumber(step.battery_percent, 1) + "%");
    if (step.distance_m !== undefined) parts.push("home " + formatNumber(step.distance_m, 0) + " m");
    if (step.nearest_m !== undefined) parts.push("nearest " + formatNumber(step.nearest_m, 2) + " m");
    if (step.sight) parts.push("saw " + String(step.sight));
    return "Step " + String(step.step || "") + ": " + parts.join(" · ") + (step.reason ? " — " + String(step.reason) : "");
  };

  const clearAutoflyTimer = () => {
    if (autoflyTimer) {
      window.clearTimeout(autoflyTimer);
      autoflyTimer = null;
    }
  };

  const renderAutoflyLive = (run) => {
    const panel = byId("autofly-live");
    if (!panel) return;
    const stepsBox = byId("autofly-live-steps");
    const stopButton = byId("autofly-stop");
    if (!run || typeof run !== "object") {
      panel.hidden = true;
      if (stepsBox) clearNode(stepsBox);
      if (stopButton) { stopButton.hidden = true; stopButton.disabled = false; stopButton.textContent = "Stop and return home"; }
      setText("autofly-live-state", "idle");
      setText("autofly-live-note", "");
      return;
    }
    const running = run.state === "running";
    const failed = run.state === "failed" || (run.state !== "running" && run.ok === false);
    panel.hidden = false;
    const stateNode = byId("autofly-live-state");
    if (stateNode) {
      stateNode.textContent = running ? (run.stopped ? "stopping" : "running") : failed ? "not started" : "finished";
      stateNode.className = "badge " + (running ? "info" : failed ? "warn" : "pass");
    }
    const lines = [];
    const events = Array.isArray(run.events) ? run.events : [];
    events.forEach((event) => {
      if (!event || typeof event !== "object") return;
      if (event.event === "start") lines.push("Started mission " + String(event.mission_id || run.mission_id || "") + " (" + String(event.waypoint_count !== undefined ? event.waypoint_count : "?") + " waypoint(s)).");
      else if (event.event === "step") lines.push(autoflyStepLine(event.step));
    });
    let latest = null;
    for (let index = events.length - 1; index >= 0; index -= 1) {
      const event = events[index];
      if (event && typeof event === "object" && (event.event === "step" || event.event === "finish")) { latest = event; break; }
    }
    if (latest && Array.isArray(latest.findings)) {
      latest.findings.slice(-3).forEach((finding) => lines.push("Finding: " + String(finding)));
    }
    if (latest && Array.isArray(latest.conversation)) {
      latest.conversation.slice(-3).forEach((event) => {
        if (!event || typeof event !== "object") return;
        lines.push((event.speaker === "drone" ? "Drone speaker: " : "Nearby: ") + String(event.text || ""));
      });
    }
    if (!running) {
      const endLine = run.error ? "Error: " + String(run.error) : run.stopped ? "Stopped by you. The drone returned home." : run.result && run.result.message ? String(run.result.message) : "";
      if (endLine) lines.push(endLine);
    }
    if (stepsBox) {
      clearNode(stepsBox);
      const shown = lines.filter(Boolean).slice(-10);
      if (!shown.length) shown.push(running ? "Waiting for the first step…" : "No steps were recorded.");
      shown.forEach((line) => stepsBox.appendChild(make("li", { text: line })));
    }
    if (stopButton) {
      stopButton.hidden = !running;
      stopButton.disabled = !running || Boolean(run.stopped) || autoflyStopRequested;
      stopButton.textContent = running && (run.stopped || autoflyStopRequested) ? "Stopping…" : "Stop and return home";
    }
    let note = "";
    if (running) note = run.stopped || autoflyStopRequested ? "Stop requested. The drone will come home." : "The page checks progress every second.";
    else if (run.state === "failed") note = "The run stopped with an error. Check the message from the page.";
    setText("autofly-live-note", note);
  };

  const scheduleAutoflyPoll = (runId) => {
    clearAutoflyTimer();
    autoflyTimer = window.setTimeout(() => { pollAutoflyRun(runId); }, 1000);
  };

  const finishAutoflyRun = async (run) => {
    clearAutoflyTimer();
    autoflyRunId = "";
    autoflyStopRequested = false;
    autoflyBusy = false;
    const trigger = autoflyTrigger;
    autoflyTrigger = null;
    if (trigger && document.body && typeof document.body.contains === "function" && document.body.contains(trigger)) {
      setBusy(trigger, false, "Flying…", "AI auto-fly");
    }
    renderAutoflyLive(run);
    if (run && run.ok && run.result) {
      showMissionResult(run.result);
      const box = byId("mission-result");
      if (box) {
        box.hidden = false;
        if (typeof box.scrollIntoView === "function") {
          try { box.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (ignored) { /* ignore */ }
        }
      }
      toast((run.result && run.result.message) || "Auto-fly finished.");
      await loadDrones();
    } else {
      showAutoflyError((run && (run.error || (run.result && run.result.message))) || "The AI auto-fly run did not start.");
    }
  };

  const pollAutoflyRun = async (runId) => {
    autoflyTimer = null;
    if (!runId || runId !== autoflyRunId) return;
    try {
      const data = await request("/api/drones/autopilot/run?run_id=" + encodeURIComponent(runId), { timeout: 30000 });
      const run = data && data.run ? data.run : null;
      if (!run) throw new Error("The run status was not returned.");
      if (runId !== autoflyRunId) return;
      renderAutoflyLive(run);
      if (run.state === "running") {
        scheduleAutoflyPoll(runId);
        return;
      }
      await finishAutoflyRun(run);
    } catch (error) {
      if (runId !== autoflyRunId) return;
      clearAutoflyTimer();
      autoflyRunId = "";
      autoflyBusy = false;
      autoflyStopRequested = false;
      autoflyTrigger = null;
      renderAutoflyLive(null);
      showAutoflyError(friendlyApiError(error, "The live auto-fly status could not be read. Refresh the drone list to check the last run."));
    }
  };

  const syncAutoflyRun = (payload) => {
    const run = payload && payload.run && typeof payload.run === "object" ? payload.run : null;
    if (run && run.state === "running") {
      autoflyBusy = true;
      autoflyRunId = String(run.run_id || "");
      renderAutoflyLive(run);
      if (!autoflyTimer) scheduleAutoflyPoll(autoflyRunId);
      return;
    }
    if (!autoflyBusy) {
      clearAutoflyTimer();
      autoflyRunId = "";
      autoflyStopRequested = false;
      autoflyTrigger = null;
      renderAutoflyLive(run);
    }
  };

  const stopAutoflyRun = async () => {
    if (!autoflyRunId) return;
    autoflyStopRequested = true;
    const button = byId("autofly-stop");
    if (button) { button.disabled = true; button.textContent = "Stopping…"; }
    setText("autofly-live-note", "Stop requested. The drone will come home.");
    try {
      const data = await request("/api/drones/autopilot/stop", { method: "POST", body: { run_id: autoflyRunId }, timeout: 30000 });
      if (data && data.run) renderAutoflyLive(data.run);
      toast("Stop requested. The drone will return home.");
    } catch (error) {
      autoflyStopRequested = false;
      if (button) { button.disabled = false; button.textContent = "Stop and return home"; }
      setText("autofly-live-note", "The stop request failed. The run may still be going.");
      showAutoflyError(friendlyApiError(error, "The run could not be stopped."));
    }
  };

  const droneStopsFromReport = (mission, report) => {
    const steps = report && Array.isArray(report.steps) ? report.steps : [];
    const centre = mission && mission.geofence && validDronePoint(mission.geofence.center) ? { lat: Number(mission.geofence.center.lat), lon: Number(mission.geofence.center.lon) } : null;
    const stops = [];
    let current = centre;
    steps.forEach((step) => {
      if (!step || typeof step !== "object") return;
      if (step.waypoint && validDronePoint(step.waypoint)) current = { lat: Number(step.waypoint.lat), lon: Number(step.waypoint.lon) };
      if (step.action === "safety_stop" || step.action === "user_stop") {
        if (current) stops.push({ lat: current.lat, lon: current.lon, label: String(step.stop || step.action) });
      }
    });
    return stops;
  };

  const saveFindingAction = async (kind, mission, finding, button, statusNode) => {
    if (!mission || !mission.drone_id) return false;
    const idleLabel = kind === "incident" ? "Incident note" : "Library note";
    setBusy(button, true, "Saving…", idleLabel);
    if (statusNode) statusNode.textContent = "";
    try {
      const route = kind === "incident" ? "/api/drones/finding/incident" : "/api/drones/finding/note";
      await request(route, {
        method: "POST",
        body: { drone_id: String(mission.drone_id), mission_id: String(mission.id || mission.mission_id || ""), finding: String(finding) },
        timeout: 30000
      });
      if (statusNode) statusNode.textContent = kind === "incident" ? "Saved as an incident note." : "Saved to the Library.";
      setBusy(button, true, kind === "incident" ? "Saved incident" : "Saved to Library", idleLabel);
      toast(kind === "incident" ? "Incident note saved locally." : "Finding saved to the Library.");
      return true;
    } catch (error) {
      setBusy(button, false, "Saving…", idleLabel);
      if (statusNode) statusNode.textContent = friendlyApiError(error, "The finding could not be saved.");
      return false;
    }
  };

  const renderFindingActions = (box, data) => {
    const report = data && data.report && typeof data.report === "object" ? data.report : null;
    const findings = report && Array.isArray(report.findings) ? report.findings.filter((item) => String(item || "").trim()) : [];
    if (!findings.length) return;
    const mission = missionById((data && data.mission_id) || (report && report.mission_id) || "");
    if (!mission || !mission.drone_id) return;
    const wrap = make("div", { className: "finding-actions" });
    wrap.appendChild(make("strong", { text: "Save a finding" }));
    findings.forEach((finding) => {
      const row = make("div", { className: "finding-row" });
      row.appendChild(make("span", { className: "finding-text", text: "Finding: " + String(finding) }));
      const status = make("span", { className: "finding-status muted small" });
      const incidentBtn = make("button", { type: "button", className: "button small secondary", text: "Incident note" });
      incidentBtn.addEventListener("click", () => { saveFindingAction("incident", mission, finding, incidentBtn, status); });
      const noteBtn = make("button", { type: "button", className: "button small secondary", text: "Library note" });
      noteBtn.addEventListener("click", () => { saveFindingAction("note", mission, finding, noteBtn, status); });
      row.appendChild(make("div", { className: "button-row finding-buttons" }, [incidentBtn, noteBtn]));
      row.appendChild(status);
      wrap.appendChild(row);
    });
    box.appendChild(wrap);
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
        if (drone.person_rule) detailParts.push("keeps back from people");
        if (Array.isArray(drone.keep_out) && drone.keep_out.length) detailParts.push(drone.keep_out.length + (drone.keep_out.length === 1 ? " keep-out zone" : " keep-out zones"));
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
    renderKeepOut();
    syncAutoflyRun(payload);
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
                disabled: autoflyBusy,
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
    if (data && data.report && typeof data.report === "object") {
      renderAutoflyDetails(box, data.report);
      renderFindingActions(box, data);
      const mission = missionById((data && data.mission_id) || (data.report && data.report.mission_id) || "");
      if (mission) {
        const drone = mission.drone_id ? droneById(mission.drone_id) : null;
        const picture = renderRoutePicture(mission, drone, droneStopsFromReport(mission, data.report));
        if (picture) box.appendChild(picture);
      }
    }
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
    if (outcome.stopped_by_user) lines.push("Stopped by user: yes");
    if (report.weather && typeof report.weather === "object") {
      const weather = report.weather;
      const weatherBits = [];
      if (weather.wind_mps !== undefined) weatherBits.push("wind " + formatNumber(weather.wind_mps, 1) + " m/s");
      if (weather.temp_c !== undefined) weatherBits.push(formatNumber(weather.temp_c, 1) + " C");
      if (weather.battery_multiplier !== undefined) weatherBits.push("battery factor x" + formatNumber(weather.battery_multiplier, 2));
      if (weatherBits.length) lines.push("Weather: " + weatherBits.join(" · "));
    }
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
    const windText = byId("autofly-wind") ? byId("autofly-wind").value.trim() : "";
    if (windText) {
      const wind = Number(windText);
      if (!Number.isFinite(wind) || wind < 0 || wind > 25) {
        setError("autofly-error", "Enter a wind speed from 0 to 25 m/s, or leave it blank.");
        return;
      }
      body.wind_mps = wind;
    }
    const tempText = byId("autofly-temp") ? byId("autofly-temp").value.trim() : "";
    if (tempText) {
      const temp = Number(tempText);
      if (!Number.isFinite(temp) || temp < -30 || temp > 50) {
        setError("autofly-error", "Enter a temperature from -30 to 50 C, or leave it blank.");
        return;
      }
      body.temp_c = temp;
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
        const weatherBits = [];
        if (mission.wind_mps !== undefined) weatherBits.push("wind " + formatNumber(mission.wind_mps, 1) + " m/s");
        if (mission.temp_c !== undefined) weatherBits.push(formatNumber(mission.temp_c, 1) + " C");
        if (mission.battery_multiplier !== undefined && Number(mission.battery_multiplier) !== 1) weatherBits.push("battery factor x" + formatNumber(mission.battery_multiplier, 2));
        if (weatherBits.length) lines.push("Weather: " + weatherBits.join(" · "));
        lines.forEach((line) => resultBox.appendChild(make("p", { text: line })));
        const picture = renderRoutePicture(mission, droneById(droneId), []);
        if (picture) resultBox.appendChild(picture);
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

  const autoFlyMission = async (id, button) => {
    if (autoflyBusy) {
      toast("AI auto-fly is already running. Wait for it to finish.");
      return;
    }
    autoflyBusy = true;
    const trigger = button || null;
    autoflyTrigger = trigger;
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
      autoflyTrigger = null;
      showAutoflyError((error && error.message) || "Surroundings could not be read.", "autofly-surroundings");
      return;
    }
    const busyLabel = "Flying…";
    setBusy(trigger, true, busyLabel, "AI auto-fly");
    try {
      const data = await request("/api/drones/autopilot/start", { method: "POST", body, timeout: 30000 });
      const run = data && data.run ? data.run : null;
      if (!run || !run.run_id) throw new Error("The auto-fly run did not start.");
      autoflyRunId = String(run.run_id);
      autoflyStopRequested = false;
      renderAutoflyLive(run);
      const panel = byId("autofly-live");
      if (panel && typeof panel.scrollIntoView === "function") {
        try { panel.scrollIntoView({ behavior: "smooth", block: "nearest" }); } catch (ignored) { /* ignore */ }
      }
      if (run.state === "running") scheduleAutoflyPoll(autoflyRunId);
      else await finishAutoflyRun(run);
    } catch (error) {
      autoflyBusy = false;
      autoflyTrigger = null;
      if (trigger && document.body && typeof document.body.contains === "function" && document.body.contains(trigger)) {
        setBusy(trigger, false, busyLabel, "AI auto-fly");
      }
      showAutoflyError(friendlyApiError(error, "The AI auto-fly run could not start."));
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
    setError("agent-watch-error", "");
    setError("agent-memory-error", "");
    setError("agent-hail-error", "");
    setError("agent-speak-error", "");
    setError("drone-talk-error", "");
    setText("agent-speak-note", "");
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
    renderMemoryJournal(drone);
    renderHails(drone);
    renderWatches(drone);
    renderWatchAlerts(drone);
    renderTalkLog(drone);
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
    renderAttachmentPresets();
    syncAgentSelection();
    renderSwarms(payload);
    renderHubPersonas(payload);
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

  /* --- State-sense watch rules --- */

  const WATCH_OPERATOR_LABELS = {
    above: "above",
    below: "below",
    equals: "equals",
    contains: "contains",
    not_contains: "does not contain"
  };

  const renderWatches = (drone) => {
    const senseSelect = byId("watch-sense");
    const senses = drone && Array.isArray(drone.attachments) ? drone.attachments : [];
    if (senseSelect) {
      const current = senseSelect.value;
      clearNode(senseSelect);
      if (!senses.length) {
        senseSelect.appendChild(make("option", { value: "", text: "Add a sense first" }));
      } else {
        senses.forEach((item) => {
          const id = String(item.id || "");
          senseSelect.appendChild(make("option", {
            value: id,
            text: String(item.name || item.kind || "Sense") + " (" + String(item.kind || "sense") + ")"
          }));
        });
        if (current && senses.some((item) => String(item.id || "") === current)) senseSelect.value = current;
      }
    }
    const box = byId("agent-watch-list");
    if (!box) return;
    clearNode(box);
    if (!drone) {
      renderListEmpty(box, "Add a drone first.");
      return;
    }
    const watches = Array.isArray(drone.watches) ? drone.watches : [];
    if (!watches.length) {
      renderListEmpty(box, "No watch rules yet.");
      return;
    }
    watches.forEach((watch) => {
      const field = watch.field ? String(watch.field) + " " : "";
      const operator = WATCH_OPERATOR_LABELS[String(watch.operator || "")] || String(watch.operator || "");
      const value = watch.value === undefined || watch.value === null ? "" : String(watch.value);
      const action = String(watch.action || "alert") === "incident" ? "logs an incident" : "raises an alert";
      const fires = Number(watch.fires || 0);
      const detail = [
        String(watch.sense_name || watch.sense_kind || "Sense"),
        field + operator + " " + value,
        action,
        watch.severity ? String(watch.severity) : "",
        fires ? "fired " + String(fires) + " time(s)" : ""
      ].filter(Boolean).join(" · ");
      box.appendChild(
        make("div", { className: "list-item" }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: String(watch.name || "Watch rule") }),
            make("span", { className: "item-detail", text: detail })
          ]),
          make("div", { className: "item-actions" }, [
            make("button", {
              type: "button",
              className: "button small danger",
              text: "Remove",
              on: { click: () => removeWatch(String(watch.id || ""), String(watch.name || "this rule")) }
            })
          ])
        ])
      );
    });
  };

  const renderWatchAlerts = (drone) => {
    const box = byId("agent-watch-alerts");
    if (!box) return;
    clearNode(box);
    if (!drone) {
      renderListEmpty(box, "Add a drone first.");
      return;
    }
    const alerts = (Array.isArray(drone.watch_alerts) ? drone.watch_alerts : []).slice().reverse();
    if (!alerts.length) {
      renderListEmpty(box, "No watch alerts yet.");
      return;
    }
    alerts.forEach((alert) => {
      const detail = [
        String(alert.action || "alert") === "incident" ? "Incident" : "Alert",
        alert.severity ? String(alert.severity) : "",
        alert.reading ? "Reading: " + String(alert.reading) : ""
      ].filter(Boolean).join(" · ");
      box.appendChild(
        make("div", { className: "list-item" }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: String(alert.title || alert.watch_name || "Watch alert") }),
            make("span", { className: "item-detail", text: detail })
          ])
        ])
      );
    });
  };

  const addWatch = async (event) => {
    event.preventDefault();
    setError("agent-watch-error", "");
    const drone = currentAgentDrone();
    if (!drone) {
      setError("agent-watch-error", "Add and select a drone first.");
      return;
    }
    const senseId = byId("watch-sense") ? byId("watch-sense").value : "";
    if (!senseId) {
      setError("agent-watch-error", "Add a sense on this drone first.");
      return;
    }
    const value = byId("watch-value") ? byId("watch-value").value.trim() : "";
    if (!value) {
      setError("agent-watch-error", "Enter a value for the rule.");
      return;
    }
    const cooldownInput = byId("watch-cooldown") ? byId("watch-cooldown").value.trim() : "";
    const cooldownRaw = cooldownInput === "" ? 60 : Number(cooldownInput);
    const body = {
      drone_id: String(drone.id || ""),
      sense_id: senseId,
      operator: byId("watch-operator") ? byId("watch-operator").value : "above",
      value,
      field: byId("watch-field") ? byId("watch-field").value.trim() : "",
      action: byId("watch-action") ? byId("watch-action").value : "alert",
      severity: byId("watch-severity") ? byId("watch-severity").value : "medium",
      name: byId("watch-name") ? byId("watch-name").value.trim() : "",
      message: byId("watch-message") ? byId("watch-message").value.trim() : "",
      cooldown_s: Number.isFinite(cooldownRaw) ? cooldownRaw : 60
    };
    const button = event.target.querySelector("button[type=submit]");
    setBusy(button, true, "Adding…", "Add watch rule");
    try {
      await request("/api/drones/watch/add", { method: "POST", body, timeout: 30000 });
      ["watch-value", "watch-field", "watch-name", "watch-message"].forEach((id) => {
        if (byId(id)) byId(id).value = "";
      });
      toast("Watch rule added.");
      await loadDrones();
    } catch (error) {
      setError("agent-watch-error", friendlyApiError(error, "The watch rule could not be added."));
    } finally {
      setBusy(button, false, "Adding…", "Add watch rule");
    }
  };

  const removeWatch = async (id, name) => {
    const drone = currentAgentDrone();
    if (!drone || !id) return;
    if (!window.confirm("Remove the watch rule “" + String(name || id) + "” from this drone?")) return;
    setError("agent-watch-error", "");
    try {
      await request("/api/drones/watch/remove", {
        method: "POST",
        body: { drone_id: String(drone.id || ""), watch_id: id },
        timeout: 30000
      });
      toast("Watch rule removed.");
      await loadDrones();
    } catch (error) {
      setError("agent-watch-error", friendlyApiError(error, "The watch rule could not be removed."));
    }
  };

  /* --- Drone agent: memory journal, hails, speaker test, talk, presets --- */

  const DRONE_TALK_MAX = 10;
  const droneTalkLog = {};
  let droneAgentAudio = null;
  let droneAgentAudioUrl = "";

  const applyDroneMemory = (drone, data) => {
    if (!drone || !data) return;
    if (Array.isArray(data.memories)) drone.memories = data.memories;
    if (data.unreviewed_memories !== undefined) drone.unreviewed_memories = Number(data.unreviewed_memories) || 0;
    if (Array.isArray(drone.memories)) drone.agent_memory_count = drone.memories.length;
    if (drone.agent) {
      setText("agent-note", "Saved agent: " + String(drone.agent.name || "") + " · remembers " + String(Number(drone.agent_memory_count) || 0) + " note(s).");
    }
    if (byId("agent-forget")) byId("agent-forget").disabled = !drone.agent || !Number(drone.agent_memory_count);
  };

  const memoryRow = (drone, memory) => {
    const memoryId = String(memory.id || "");
    const row = make("div", { className: "list-item memory-row" });
    const memoryAction = async (button, body, busyLabel, idleLabel, fallback) => {
      setError("agent-memory-error", "");
      setBusy(button, true, busyLabel, idleLabel);
      try {
        const data = await request("/api/drones/agent/memory/update", {
          method: "POST",
          body: Object.assign({ drone_id: String(drone.id || ""), memory_id: memoryId }, body),
          timeout: 30000
        });
        applyDroneMemory(drone, data);
        renderMemoryJournal(drone);
        return data;
      } catch (error) {
        setError("agent-memory-error", friendlyApiError(error, fallback));
        setBusy(button, false, busyLabel, idleLabel);
        return null;
      }
    };
    const buildView = () => {
      clearNode(row);
      const head = make("div", { className: "memory-head" }, [
        memory.pinned ? make("span", { className: "badge info", text: "Pinned" }) : null,
        memory.reviewed === false ? make("span", { className: "badge warn", text: "New" }) : null,
        memory.kind ? make("span", { className: "muted small", text: String(memory.kind) }) : null,
        memory.at ? make("span", { className: "muted small", text: formatTime(memory.at) }) : null
      ]);
      row.appendChild(make("div", { className: "item-main" }, [
        head,
        make("p", { className: "memory-text", text: String(memory.text || "") })
      ]));
      const actions = make("div", { className: "item-actions memory-actions" });
      const pinLabel = memory.pinned ? "Unpin" : "Pin";
      const pinBtn = make("button", { type: "button", className: "button small secondary", text: pinLabel });
      pinBtn.addEventListener("click", () => { memoryAction(pinBtn, { pinned: !memory.pinned }, "Saving…", pinLabel, "The memory note could not be updated."); });
      actions.appendChild(pinBtn);
      const editBtn = make("button", { type: "button", className: "button small secondary", text: "Edit" });
      editBtn.addEventListener("click", buildEdit);
      actions.appendChild(editBtn);
      if (memory.reviewed === false) {
        const reviewBtn = make("button", { type: "button", className: "button small secondary", text: "Mark reviewed" });
        reviewBtn.addEventListener("click", () => { memoryAction(reviewBtn, { reviewed: true }, "Saving…", "Mark reviewed", "The memory note could not be updated."); });
        actions.appendChild(reviewBtn);
      }
      const deleteBtn = make("button", { type: "button", className: "button small danger", text: "Delete" });
      deleteBtn.addEventListener("click", async () => {
        if (!window.confirm("Delete this memory note?")) return;
        setError("agent-memory-error", "");
        setBusy(deleteBtn, true, "Deleting…", "Delete");
        try {
          const data = await request("/api/drones/agent/memory/delete", {
            method: "POST",
            body: { drone_id: String(drone.id || ""), memory_id: memoryId },
            timeout: 30000
          });
          applyDroneMemory(drone, data);
          renderMemoryJournal(drone);
          toast("Memory note deleted.");
        } catch (error) {
          setError("agent-memory-error", friendlyApiError(error, "The memory note could not be deleted."));
          setBusy(deleteBtn, false, "Deleting…", "Delete");
        }
      });
      actions.appendChild(deleteBtn);
      row.appendChild(actions);
    };
    const buildEdit = () => {
      clearNode(row);
      const input = make("textarea", { className: "memory-edit", rows: "2", maxlength: "300", value: String(memory.text || "") });
      row.appendChild(input);
      const actions = make("div", { className: "button-row memory-actions" });
      const saveBtn = make("button", { type: "button", className: "button small primary", text: "Save" });
      const cancelBtn = make("button", { type: "button", className: "button small secondary", text: "Cancel" });
      cancelBtn.addEventListener("click", buildView);
      saveBtn.addEventListener("click", async () => {
        const text = input.value.trim();
        if (!text) {
          setError("agent-memory-error", "Memory text cannot be empty.");
          return;
        }
        const data = await memoryAction(saveBtn, { text }, "Saving…", "Save", "The memory note could not be saved.");
        if (data) toast("Memory note saved.");
      });
      actions.appendChild(saveBtn);
      actions.appendChild(cancelBtn);
      row.appendChild(actions);
    };
    buildView();
    return row;
  };

  const renderMemoryJournal = (drone) => {
    const box = byId("agent-memory-list");
    const countNode = byId("agent-memory-count");
    const reviewAll = byId("agent-memory-review-all");
    if (!box) return;
    const memories = drone && Array.isArray(drone.memories) ? drone.memories : [];
    const unreviewed = drone ? Number(drone.unreviewed_memories || 0) : 0;
    if (countNode) {
      countNode.textContent = drone
        ? memories.length + (memories.length === 1 ? " memory note" : " memory notes") + (unreviewed ? " · " + unreviewed + " new" : "")
        : "";
    }
    if (reviewAll) {
      reviewAll.hidden = !unreviewed;
      reviewAll.disabled = !unreviewed;
    }
    clearNode(box);
    if (!drone) {
      renderListEmpty(box, "Add a drone first.");
      return;
    }
    if (!memories.length) {
      renderListEmpty(box, "No memories yet. Auto-fly runs add new notes for review.");
      return;
    }
    memories.forEach((memory) => {
      if (memory && typeof memory === "object") box.appendChild(memoryRow(drone, memory));
    });
  };

  const reviewAllMemories = async () => {
    const drone = currentAgentDrone();
    if (!drone) return;
    const button = byId("agent-memory-review-all");
    setError("agent-memory-error", "");
    setBusy(button, true, "Saving…", "Review all");
    try {
      const data = await request("/api/drones/agent/memory/review", {
        method: "POST",
        body: { drone_id: String(drone.id || "") },
        timeout: 30000
      });
      applyDroneMemory(drone, data);
      setBusy(button, false, "Saving…", "Review all");
      renderMemoryJournal(drone);
      toast("Marked " + String(Number(data && data.changed) || 0) + " memory note(s) as reviewed.");
    } catch (error) {
      setError("agent-memory-error", friendlyApiError(error, "The memories could not be updated."));
      setBusy(button, false, "Saving…", "Review all");
      if (button) button.hidden = !Number(drone.unreviewed_memories || 0);
    }
  };

  const stopDroneSpeakerAudio = () => {
    if (droneAgentAudio) {
      try { droneAgentAudio.pause(); } catch (ignored) { /* ignore */ }
      droneAgentAudio = null;
    }
    if (droneAgentAudioUrl) {
      try { URL.revokeObjectURL(droneAgentAudioUrl); } catch (ignored) { /* ignore */ }
      droneAgentAudioUrl = "";
    }
  };

  const playDroneSpeakerAudio = (encoded, mime) => {
    if (typeof window.Audio !== "function" || typeof window.atob !== "function") return false;
    if (typeof Blob !== "function" || typeof URL === "undefined" || typeof URL.createObjectURL !== "function") return false;
    try {
      const binary = window.atob(String(encoded || ""));
      const bytes = new Uint8Array(binary.length);
      for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
      stopDroneSpeakerAudio();
      const blob = new Blob([bytes], { type: String(mime || "audio/wav") });
      const url = URL.createObjectURL(blob);
      droneAgentAudioUrl = url;
      const audio = new window.Audio(url);
      droneAgentAudio = audio;
      const cleanup = () => {
        if (droneAgentAudio === audio) droneAgentAudio = null;
        if (droneAgentAudioUrl === url) {
          try { URL.revokeObjectURL(url); } catch (ignored) { /* ignore */ }
          droneAgentAudioUrl = "";
        }
      };
      if (typeof audio.addEventListener === "function") {
        audio.addEventListener("ended", cleanup);
        audio.addEventListener("error", cleanup);
      }
      const played = audio.play();
      if (played && typeof played.catch === "function") {
        played.catch(() => cleanup());
      }
      return true;
    } catch (ignored) {
      return false;
    }
  };

  const speakDroneLine = async (drone, payload, statusNode, button, idleLabel, errorId) => {
    if (!drone) return;
    const label = idleLabel || "Speak";
    if (errorId) setError(errorId, "");
    const status = typeof statusNode === "string" ? byId(statusNode) : statusNode;
    setBusy(button, true, "Speaking…", label);
    if (status) status.textContent = "Preparing the speaker test…";
    try {
      const data = await request("/api/drones/speak", {
        method: "POST",
        body: Object.assign({ drone_id: String(drone.id || "") }, payload || {}),
        timeout: 60000
      });
      let line = "Speaking: " + String((data && data.spoken) || "");
      if (data && data.audio_available && data.audio_base64) {
        if (playDroneSpeakerAudio(data.audio_base64, data.mime)) line += " · Playing audio.";
        else line += " · Audio is not available in this browser." + (data.detail ? " " + String(data.detail) : "");
      } else {
        line += " · " + (String(data && data.detail) || "No local voice is installed, so no audio was played.");
      }
      if (status) status.textContent = line;
    } catch (error) {
      const message = friendlyApiError(error, "The speaker test failed.");
      if (errorId) setError(errorId, message);
      if (status) status.textContent = message;
    } finally {
      setBusy(button, false, "Speaking…", label);
    }
  };

  const droneHasSpeaker = (drone) => Boolean(drone && drone.capabilities && typeof drone.capabilities === "object" && drone.capabilities.speaker);

  const renderHails = (drone) => {
    const box = byId("agent-hail-list");
    const note = byId("agent-speaker-note");
    const hasSpeaker = droneHasSpeaker(drone);
    if (note) {
      note.textContent = !drone
        ? "Add a drone first."
        : hasSpeaker
          ? "This drone has a speaker. Test a hail or a typed line, or let the agent speak during a talk."
          : "This drone has no speaker. Add a speaker when you add the drone to test speech.";
    }
    const catalog = state.drones && state.drones.agent_catalog && typeof state.drones.agent_catalog === "object" ? state.drones.agent_catalog : {};
    const maxHails = Number(catalog.max_hails) || 8;
    const hails = drone && Array.isArray(drone.hails) ? drone.hails : [];
    if (box) {
      clearNode(box);
      if (!drone) renderListEmpty(box, "Add a drone first.");
      else if (!hails.length) renderListEmpty(box, "No hails saved yet. Add a short line the drone can say.");
      hails.forEach((hail) => {
        if (!hail || typeof hail !== "object") return;
        const hailId = String(hail.id || "");
        const testBtn = make("button", { type: "button", className: "button small secondary", text: "Test speaker", disabled: !hasSpeaker });
        testBtn.addEventListener("click", () => { speakDroneLine(drone, { hail_id: hailId }, "agent-speak-note", testBtn, "Test speaker", "agent-speak-error"); });
        const removeBtn = make("button", { type: "button", className: "button small danger", text: "Remove" });
        removeBtn.addEventListener("click", async () => {
          if (!window.confirm("Remove the hail “" + String(hail.name || hail.text || "this line") + "”?")) return;
          setError("agent-hail-error", "");
          setBusy(removeBtn, true, "Removing…", "Remove");
          try {
            const data = await request("/api/drones/hail/remove", {
              method: "POST",
              body: { drone_id: String(drone.id || ""), hail_id: hailId },
              timeout: 30000
            });
            if (data && Array.isArray(data.hails)) drone.hails = data.hails;
            renderHails(drone);
            toast("Hail removed.");
          } catch (error) {
            setError("agent-hail-error", friendlyApiError(error, "The hail could not be removed."));
            setBusy(removeBtn, false, "Removing…", "Remove");
          }
        });
        box.appendChild(make("div", { className: "list-item hail-row" }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: String(hail.name || "Hail") }),
            make("span", { className: "item-detail", text: String(hail.text || "") })
          ]),
          make("div", { className: "item-actions" }, [testBtn, removeBtn])
        ]));
      });
      if (drone && hails.length >= maxHails) {
        box.appendChild(make("p", { className: "muted small", text: "This drone has the maximum of " + String(maxHails) + " saved hails. Remove one to add another." }));
      }
    }
    const speakBtn = byId("speaker-test-submit");
    if (speakBtn) speakBtn.disabled = !hasSpeaker;
  };

  const addHail = async (event) => {
    event.preventDefault();
    setError("agent-hail-error", "");
    const drone = currentAgentDrone();
    if (!drone) {
      setError("agent-hail-error", "Add and select a drone first.");
      return;
    }
    const name = byId("hail-name") ? byId("hail-name").value.trim() : "";
    const text = byId("hail-text") ? byId("hail-text").value.trim() : "";
    if (!text) {
      setError("agent-hail-error", "Enter a short line for the drone to say.");
      return;
    }
    const catalog = state.drones && state.drones.agent_catalog && typeof state.drones.agent_catalog === "object" ? state.drones.agent_catalog : {};
    const maxHails = Number(catalog.max_hails) || 8;
    const existing = Array.isArray(drone.hails) ? drone.hails : [];
    if (existing.length >= maxHails) {
      setError("agent-hail-error", "This drone has the maximum of " + String(maxHails) + " saved hails. Remove one first.");
      return;
    }
    const button = byId("hail-add-button") || (event.target && event.target.querySelector ? event.target.querySelector("button[type=submit]") : null);
    setBusy(button, true, "Adding…", "Add hail");
    try {
      const data = await request("/api/drones/hail/add", {
        method: "POST",
        body: { drone_id: String(drone.id || ""), name, text },
        timeout: 30000
      });
      if (data && Array.isArray(data.hails)) drone.hails = data.hails;
      if (byId("hail-name")) byId("hail-name").value = "";
      if (byId("hail-text")) byId("hail-text").value = "";
      renderHails(drone);
      toast("Hail saved.");
    } catch (error) {
      setError("agent-hail-error", friendlyApiError(error, "The hail could not be saved."));
    } finally {
      setBusy(button, false, "Adding…", "Add hail");
    }
  };

  const submitSpeakerTest = async (event) => {
    event.preventDefault();
    setError("agent-speak-error", "");
    const drone = currentAgentDrone();
    if (!drone) {
      setError("agent-speak-error", "Add and select a drone first.");
      return;
    }
    if (!droneHasSpeaker(drone)) {
      setError("agent-speak-error", "This drone has no speaker. Add a speaker when you add the drone.");
      return;
    }
    const text = byId("speaker-test-text") ? byId("speaker-test-text").value.trim() : "";
    if (!text) {
      setError("agent-speak-error", "Type a short line to test the speaker.");
      return;
    }
    await speakDroneLine(drone, { text }, "agent-speak-note", byId("speaker-test-submit"), "Speak", "agent-speak-error");
  };

  const renderTalkLog = (drone) => {
    const box = byId("drone-talk-log");
    if (!box) return;
    clearNode(box);
    if (!drone) {
      renderListEmpty(box, "Add a drone first.");
      return;
    }
    const exchanges = Array.isArray(droneTalkLog[String(drone.id || "")]) ? droneTalkLog[String(drone.id || "")] : [];
    if (!exchanges.length) {
      renderListEmpty(box, "No talk yet. Say hello to your drone agent.");
      return;
    }
    const hasSpeaker = droneHasSpeaker(drone);
    exchanges.slice(-DRONE_TALK_MAX).forEach((exchange) => {
      const entry = make("div", { className: "talk-entry" });
      entry.appendChild(make("p", { className: "talk-you", text: "You: " + String(exchange.message || "") }));
      entry.appendChild(make("p", { className: "talk-drone", text: String(exchange.agentName || "Drone") + ": " + String(exchange.reply || "") }));
      if (Array.isArray(exchange.notes) && exchange.notes.length) {
        entry.appendChild(make("p", { className: "muted small", text: "Note: " + exchange.notes.map(String).join(" · ") }));
      }
      const speech = exchange.speech && typeof exchange.speech === "object" ? exchange.speech : null;
      if (speech) {
        const speechText = String(speech.text || exchange.reply || "");
        const bits = ["Speech: " + speechText];
        if (speech.audio_available) bits.push("audio ready");
        else if (speech.detail) bits.push(String(speech.detail));
        entry.appendChild(make("p", { className: "muted small talk-speech", text: bits.join(" · ") }));
        if (hasSpeaker && speechText) {
          const status = make("p", { className: "muted small talk-status" });
          const speakBtn = make("button", { type: "button", className: "button small secondary", text: "Speak this line" });
          speakBtn.addEventListener("click", () => { speakDroneLine(drone, { text: speechText }, status, speakBtn, "Speak this line", "agent-speak-error"); });
          entry.appendChild(make("div", { className: "button-row" }, [speakBtn]));
          entry.appendChild(status);
        }
      }
      box.appendChild(entry);
    });
  };

  const sendDroneTalk = async (event) => {
    event.preventDefault();
    setError("drone-talk-error", "");
    const drone = currentAgentDrone();
    if (!drone) {
      setError("drone-talk-error", "Add and select a drone first.");
      return;
    }
    if (!drone.agent) {
      setError("drone-talk-error", "Give this drone an agent first, then talk with it.");
      return;
    }
    const input = byId("drone-talk-message");
    const message = input ? input.value.trim() : "";
    if (!message) {
      setError("drone-talk-error", "Type a message first.");
      return;
    }
    const button = byId("drone-talk-send") || (event.target && event.target.querySelector ? event.target.querySelector("button[type=submit]") : null);
    setBusy(button, true, "Talking…", "Talk");
    try {
      const data = await request("/api/drones/talk", {
        method: "POST",
        body: { drone_id: String(drone.id || ""), message: message.slice(0, 300) },
        timeout: 120000
      });
      const id = String(drone.id || "");
      const list = Array.isArray(droneTalkLog[id]) ? droneTalkLog[id] : [];
      list.push({
        message,
        reply: String((data && data.reply) || ""),
        notes: Array.isArray(data && data.notes) ? data.notes : [],
        speech: data && data.speech && typeof data.speech === "object" ? data.speech : null,
        agentName: String((data && data.agent && data.agent.name) || (drone.agent && drone.agent.name) || "Drone")
      });
      droneTalkLog[id] = list.slice(-DRONE_TALK_MAX);
      if (input) input.value = "";
      renderTalkLog(drone);
    } catch (error) {
      setError("drone-talk-error", friendlyApiError(error, "The drone agent could not answer."));
    } finally {
      setBusy(button, false, "Talking…", "Talk");
    }
  };

  const clearDroneTalk = () => {
    const drone = currentAgentDrone();
    if (!drone) return;
    droneTalkLog[String(drone.id || "")] = [];
    setError("drone-talk-error", "");
    renderTalkLog(drone);
  };

  const attachmentPresets = () => {
    const payload = state.drones || {};
    const catalog = payload.agent_catalog && typeof payload.agent_catalog === "object" ? payload.agent_catalog : {};
    return Array.isArray(catalog.presets) ? catalog.presets : [];
  };

  const renderAttachmentPresets = () => {
    const select = byId("attachment-preset");
    if (!select) return;
    const presets = attachmentPresets();
    const current = select.value;
    clearNode(select);
    select.appendChild(make("option", { value: "", text: presets.length ? "Choose a preset…" : "No presets" }));
    presets.forEach((preset, index) => {
      if (!preset || typeof preset !== "object") return;
      const label = String(preset.name || preset.kind || "Preset") + (preset.kind ? " (" + String(preset.kind) + ")" : "");
      const option = make("option", { value: String(index), text: label });
      if (preset.hint) option.setAttribute("title", String(preset.hint));
      select.appendChild(option);
    });
    let stillThere = false;
    const options = select.options || [];
    for (let index = 0; index < options.length; index += 1) {
      if (options[index] && String(options[index].value) === current) stillThere = true;
    }
    select.value = stillThere ? current : "";
  };

  const applyAttachmentPreset = () => {
    const select = byId("attachment-preset");
    const hint = byId("attachment-preset-hint");
    if (!select) return;
    const presets = attachmentPresets();
    const index = Number(select.value);
    const preset = select.value !== "" && Number.isInteger(index) && index >= 0 && index < presets.length ? presets[index] : null;
    if (hint) hint.textContent = preset ? String(preset.hint || "") : "";
    if (!preset) return;
    const kindSelect = byId("attachment-kind");
    if (kindSelect) {
      const wanted = String(preset.kind || "custom");
      let found = false;
      const options = kindSelect.options || [];
      for (let i = 0; i < options.length; i += 1) {
        if (options[i] && String(options[i].value) === wanted) found = true;
      }
      kindSelect.value = found ? wanted : "custom";
    }
    if (byId("attachment-name")) byId("attachment-name").value = String(preset.name || "");
    if (byId("attachment-notes")) byId("attachment-notes").value = String(preset.hint || "");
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

  /* --- Drone swarms, hub presence, failover, and hub talk --- */

  const swarmHubState = { swarms: [], hubs: [], failovers: [], drones: [] };
  const swarmPollTimers = {};
  const HUB_TALK_MAX = 10;
  const hubTalkLog = {};

  const renderSwarms = (payload) => {
    const data = payload && typeof payload === "object" ? payload : {};
    const swarms = Array.isArray(data.swarms) ? data.swarms : [];
    const drones = Array.isArray(data.drones) ? data.drones : [];
    swarmHubState.swarms = swarms;
    swarmHubState.drones = drones;
    const dronePick = byId("swarm-drones");
    if (dronePick) {
      const selected = new Set(Array.from(dronePick.selectedOptions || []).map((option) => option.value));
      clearNode(dronePick);
      drones.forEach((drone) => {
        const id = String(drone.id || "");
        const label = String(drone.name || id) + (drone.agent && drone.agent.name ? " · " + String(drone.agent.name) : "");
        const option = make("option", { value: id, text: label });
        if (selected.has(id)) option.selected = true;
        dronePick.appendChild(option);
      });
    }
    const list = byId("swarm-list");
    if (list) {
      clearNode(list);
      if (!swarms.length) renderListEmpty(list, "No swarms yet. Pick two or more drones and create one.");
      swarms.forEach((swarm) => {
        const swarmId = String(swarm.id || "");
        const members = Array.isArray(swarm.members) ? swarm.members : [];
        const modeText = swarm.mode === "sync" ? "in sync" : "on their own";
        const main = make("div", { className: "item-main" }, [
          make("strong", { text: String(swarm.name || "Swarm") + " · " + modeText + " · " + String(swarm.status || "idle") }),
          make("span", {
            className: "item-detail",
            text: members.map((member) => String(member.drone_name || member.drone_id) + ": " + String(member.state || "idle") + (member.mission_id ? "" : " (no mission)")).join(" · ")
          })
        ]);
        const messages = Array.isArray(swarm.messages) ? swarm.messages.slice(-8) : [];
        messages.forEach((message) => {
          const stamp = Number(message.at) ? new Date(Number(message.at) * 1000).toLocaleTimeString() : "";
          const route = String(message.from_name || message.from_drone || "?") + (message.to_name ? " → " + String(message.to_name) : "");
          main.appendChild(make("div", { className: "item-detail", text: [stamp, route, String(message.text || "")].filter(Boolean).join(" · ") }));
        });
        const actions = make("div", { className: "item-actions" });
        if (swarm.mode === "independent") {
          members.forEach((member) => {
            const memberId = String(member.drone_id || "");
            const memberName = String(member.agent_name || member.drone_name || memberId);
            if (member.active) {
              actions.appendChild(make("button", {
                type: "button", className: "button small danger", text: "Stop " + memberName,
                on: { click: (event) => stopSwarm(swarmId, memberId, event.currentTarget) }
              }));
            } else {
              actions.appendChild(make("button", {
                type: "button", className: "button small primary", text: "Start " + memberName,
                on: { click: (event) => startSwarm(swarmId, memberId, event.currentTarget) }
              }));
            }
          });
        } else {
          actions.appendChild(make("button", {
            type: "button", className: "button small primary", text: "Start sync", disabled: Boolean(swarm.active),
            on: { click: (event) => startSwarm(swarmId, "", event.currentTarget) }
          }));
        }
        if (swarm.active) {
          actions.appendChild(make("button", {
            type: "button", className: "button small danger", text: "Stop",
            on: { click: (event) => stopSwarm(swarmId, "", event.currentTarget) }
          }));
        }
        actions.appendChild(make("button", {
          type: "button", className: "button small danger", text: "Remove", disabled: Boolean(swarm.active),
          on: { click: () => removeSwarm(swarmId) }
        }));
        list.appendChild(make("div", { className: "list-item" }, [main, actions]));
      });
    }
    const saySwarm = byId("swarm-say-swarm");
    if (saySwarm) {
      const current = saySwarm.value;
      clearNode(saySwarm);
      swarms.forEach((swarm) => saySwarm.appendChild(make("option", { value: String(swarm.id || ""), text: String(swarm.name || swarm.id) })));
      if (current && swarms.some((swarm) => String(swarm.id || "") === current)) saySwarm.value = current;
      else if (swarms.length) saySwarm.value = String(swarms[0].id || "");
    }
    syncSwarmSayMembers();
  };

  const syncSwarmSayMembers = () => {
    const swarmId = byId("swarm-say-swarm") ? byId("swarm-say-swarm").value : "";
    const swarm = (swarmHubState.swarms || []).find((item) => String(item.id || "") === swarmId) || null;
    const members = swarm && Array.isArray(swarm.members) ? swarm.members : [];
    const from = byId("swarm-say-from");
    const to = byId("swarm-say-to");
    if (from) {
      const current = from.value;
      clearNode(from);
      members.forEach((member) => from.appendChild(make("option", { value: String(member.drone_id || ""), text: String(member.agent_name || member.drone_name || member.drone_id) })));
      if (current && members.some((member) => String(member.drone_id) === current)) from.value = current;
    }
    if (to) {
      const current = to.value;
      clearNode(to);
      to.appendChild(make("option", { value: "", text: "All peers" }));
      members.forEach((member) => to.appendChild(make("option", { value: String(member.drone_id || ""), text: String(member.agent_name || member.drone_name || member.drone_id) })));
      if (current && members.some((member) => String(member.drone_id) === current)) to.value = current;
    }
  };

  const pollSwarm = (swarmId) => {
    if (swarmPollTimers[swarmId]) window.clearTimeout(swarmPollTimers[swarmId]);
    const tick = async () => {
      let stillActive = false;
      try {
        await loadDrones();
        const current = (swarmHubState.swarms || []).find((item) => String(item.id || "") === String(swarmId));
        stillActive = Boolean(current && current.active);
      } catch (error) {
        stillActive = false;
      }
      if (stillActive) swarmPollTimers[swarmId] = window.setTimeout(tick, 1500);
      else delete swarmPollTimers[swarmId];
    };
    swarmPollTimers[swarmId] = window.setTimeout(tick, 600);
  };

  const startSwarm = async (swarmId, droneId, button) => {
    setError("swarm-error", "");
    if (button) setBusy(button, true);
    try {
      const body = { swarm_id: swarmId };
      if (droneId) body.drone_id = droneId;
      await request("/api/drones/swarm/start", { method: "POST", body, timeout: 60000 });
      toast("Swarm started.");
      await loadDrones();
      pollSwarm(swarmId);
    } catch (error) {
      setError("swarm-error", friendlyApiError(error, "The swarm could not start."));
      if (button) setBusy(button, false);
    }
  };

  const stopSwarm = async (swarmId, droneId, button) => {
    setError("swarm-error", "");
    if (button) setBusy(button, true);
    try {
      const body = { swarm_id: swarmId };
      if (droneId) body.drone_id = droneId;
      await request("/api/drones/swarm/stop", { method: "POST", body, timeout: 30000 });
      toast("Stop requested. Drones return home.");
      await loadDrones();
      pollSwarm(swarmId);
    } catch (error) {
      setError("swarm-error", friendlyApiError(error, "The swarm could not stop."));
      if (button) setBusy(button, false);
    }
  };

  const removeSwarm = async (swarmId) => {
    setError("swarm-error", "");
    try {
      await request("/api/drones/swarm/remove", { method: "POST", body: { swarm_id: swarmId }, timeout: 30000 });
      toast("Swarm removed.");
      await loadDrones();
    } catch (error) {
      setError("swarm-error", friendlyApiError(error, "The swarm could not be removed."));
    }
  };

  const renderHubPersonas = (payload) => {
    const data = payload && typeof payload === "object" ? payload : {};
    const hubs = Array.isArray(data.hub_personas) ? data.hub_personas : [];
    const drones = Array.isArray(data.drones) ? data.drones : [];
    swarmHubState.hubs = hubs;
    swarmHubState.drones = drones;
    const list = byId("hub-list");
    if (list) {
      clearNode(list);
      if (!hubs.length) renderListEmpty(list, "No hubs were returned.");
      hubs.forEach((hub) => {
        const hubId = String(hub.hub_id || "");
        const occupied = Boolean(hub.occupied && hub.agent && hub.agent.name);
        const detail = occupied
          ? [
              hub.agent.role ? String(hub.agent.role) : "",
              String(Number(hub.memory_count) || 0) + " memory note(s)",
              hub.source_drone_name ? "home " + String(hub.source_drone_name) + (hub.source_present ? "" : " (offline)") : ""
            ].filter(Boolean).join(" · ")
          : "No agent hosted";
        const actions = make("div", { className: "item-actions" });
        if (occupied) {
          actions.appendChild(make("button", {
            type: "button", className: "button small danger", text: "Remove",
            on: { click: (event) => removeHubPersona(hubId, event.currentTarget) }
          }));
        }
        list.appendChild(make("div", { className: "list-item" }, [
          make("div", { className: "item-main" }, [
            make("strong", { text: String(hub.hub_label || hubId) + (occupied ? " · " + String(hub.agent.name || "Agent") : "") }),
            make("span", { className: "item-detail", text: detail })
          ]),
          actions
        ]));
      });
    }
    const agentDrones = drones.filter((drone) => drone && drone.agent && drone.agent.name);
    const spareDrones = drones.filter((drone) => !(drone && drone.agent && drone.agent.name));
    const fillSelect = (id, items, emptyLabel) => {
      const select = byId(id);
      if (!select) return;
      const current = select.value;
      clearNode(select);
      if (!items.length) select.appendChild(make("option", { value: "", text: emptyLabel }));
      items.forEach((item) => select.appendChild(make("option", { value: item.value, text: item.label })));
      if (current && items.some((item) => item.value === current)) select.value = current;
    };
    fillSelect("hub-host-drone", agentDrones.map((drone) => ({ value: String(drone.id || ""), label: String(drone.name || drone.id) + " · " + String(drone.agent.name) })), "No drone has an agent yet");
    fillSelect("failover-drone", agentDrones.map((drone) => ({ value: String(drone.id || ""), label: String(drone.name || drone.id) + " · " + String(drone.agent.name) })), "No drone has an agent");
    const targets = hubs.map((hub) => ({
      value: "hub:" + String(hub.hub_id || ""),
      label: "Hub: " + String(hub.hub_label || hub.hub_id) + (hub.occupied && hub.agent ? " (occupied by " + String(hub.agent.name || "Agent") + ")" : " (free)")
    }));
    spareDrones.forEach((drone) => targets.push({ value: "drone:" + String(drone.id || ""), label: "Spare drone: " + String(drone.name || drone.id) }));
    fillSelect("failover-target", targets, "No spare drone or hub");
    fillSelect("hub-rehome-drone", spareDrones.map((drone) => ({ value: String(drone.id || ""), label: String(drone.name || drone.id) })), "No spare drone");
    const talkHub = byId("hub-talk-id");
    if (talkHub && hubs.length) {
      const current = talkHub.value || "phone";
      clearNode(talkHub);
      hubs.forEach((hub) => talkHub.appendChild(make("option", {
        value: String(hub.hub_id || ""),
        text: String(hub.hub_label || hub.hub_id) + (hub.occupied && hub.agent ? " · " + String(hub.agent.name || "Agent") : "")
      })));
      talkHub.value = hubs.some((hub) => String(hub.hub_id || "") === current) ? current : String(hubs[0].hub_id || "phone");
    }
  };

  const removeHubPersona = async (hubId, button) => {
    setError("drone-hub-error", "");
    if (button) setBusy(button, true);
    try {
      await request("/api/drones/hub/remove", { method: "POST", body: { hub_id: hubId }, timeout: 30000 });
      toast("Hub agent removed.");
      await loadDrones();
    } catch (error) {
      setError("drone-hub-error", friendlyApiError(error, "The hub agent could not be removed."));
      if (button) setBusy(button, false);
    }
  };

  const stopHubReading = () => {
    if (typeof fieldStopAudio === "function") {
      try {
        fieldStopAudio();
      } catch (error) {
        /* nothing to stop */
      }
    }
    const stop = byId("hub-talk-stop-reading");
    if (stop) stop.hidden = true;
    setText("hub-talk-status", "");
  };

  const readHubReply = async (text) => {
    const spoken = String(text || "").trim();
    if (!spoken) return;
    const button = byId("hub-talk-read");
    const stop = byId("hub-talk-stop-reading");
    setError("drone-hub-error", "");
    setBusy(button, true, "Reading…", "Read aloud");
    setText("hub-talk-status", "Preparing the local voice…");
    try {
      const data = await request("/api/field-mode/speech", {
        method: "POST",
        body: { text: spoken.slice(0, 2000) },
        timeout: 60000
      });
      const segments = data && Array.isArray(data.segments) ? data.segments : [];
      if (!data || !data.ok || !segments.length) {
        setText("hub-talk-status", String((data && (data.detail || data.reason)) || "No local voice is installed on this computer."));
        return;
      }
      if (typeof playFieldAudioSegments !== "function") {
        setText("hub-talk-status", "Local audio is not available on this page.");
        return;
      }
      if (stop) stop.hidden = false;
      setText("hub-talk-status", "Reading the reply with the local voice…");
      playFieldAudioSegments(segments, (reason) => {
        if (stop) stop.hidden = true;
        setText("hub-talk-status", reason === "ended" ? "" : "The reply could not be played. The text is shown above.");
      });
    } catch (error) {
      setText("hub-talk-status", friendlyApiError(error, "The reply could not be read aloud."));
    } finally {
      setBusy(button, false, "Reading…", "Read aloud");
    }
  };

  const hubTalkHubId = () => (byId("hub-talk-id") ? byId("hub-talk-id").value : "phone");

  const renderHubTalkLog = () => {
    const box = byId("hub-talk-log");
    if (!box) return;
    clearNode(box);
    const hubId = hubTalkHubId();
    const exchanges = Array.isArray(hubTalkLog[hubId]) ? hubTalkLog[hubId] : [];
    const readButton = byId("hub-talk-read");
    if (readButton) readButton.disabled = !exchanges.length;
    if (!exchanges.length) {
      renderListEmpty(box, "No hub talk yet. Say hello to the hosted agent.");
      return;
    }
    exchanges.slice(-HUB_TALK_MAX).forEach((exchange) => {
      const entry = make("div", { className: "talk-entry" });
      entry.appendChild(make("p", { className: "talk-you", text: "You: " + String(exchange.message || "") }));
      entry.appendChild(make("p", { className: "talk-drone", text: String(exchange.agentName || "Agent") + ": " + String(exchange.reply || "") }));
      box.appendChild(entry);
    });
  };

  const sendHubTalk = async (event) => {
    event.preventDefault();
    setError("hub-talk-error", "");
    const hubId = hubTalkHubId();
    const input = byId("hub-talk-message");
    const message = input ? String(input.value || "").trim() : "";
    if (!message) {
      setError("hub-talk-error", "Type a message first, or use Dictate.");
      return;
    }
    const hub = (swarmHubState.hubs || []).find((item) => String(item.hub_id || "") === hubId);
    if (!hub || !hub.occupied) {
      setError("hub-talk-error", "Host a drone agent on this hub first.");
      return;
    }
    const button = byId("hub-talk-send");
    setBusy(button, true, "Talking…", "Talk");
    try {
      const data = await request("/api/drones/hub/talk", {
        method: "POST",
        body: { hub_id: hubId, message: message.slice(0, 240) },
        timeout: 120000
      });
      const list = Array.isArray(hubTalkLog[hubId]) ? hubTalkLog[hubId] : [];
      list.push({
        message,
        reply: String((data && data.reply) || ""),
        agentName: String((data && data.agent && data.agent.name) || (hub.agent && hub.agent.name) || "Agent")
      });
      hubTalkLog[hubId] = list.slice(-HUB_TALK_MAX);
      if (input) input.value = "";
      renderHubTalkLog();
      if (data && data.reason) setText("hub-talk-status", String(data.reason));
    } catch (error) {
      setError("hub-talk-error", friendlyApiError(error, "The hub agent could not answer."));
    } finally {
      setBusy(button, false, "Talking…", "Talk");
    }
  };

  const bindDrones = () => {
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
    const watchForm = byId("watch-form");
    if (watchForm) watchForm.addEventListener("submit", addWatch);
    const watchAction = byId("watch-action");
    const watchSeverity = byId("watch-severity");
    if (watchAction && watchSeverity) {
      watchAction.addEventListener("change", () => {
        watchSeverity.value = watchAction.value === "incident" ? "high" : "medium";
      });
    }
    const attachmentPreset = byId("attachment-preset");
    if (attachmentPreset) attachmentPreset.addEventListener("change", applyAttachmentPreset);
    const memoryReviewAll = byId("agent-memory-review-all");
    if (memoryReviewAll) memoryReviewAll.addEventListener("click", reviewAllMemories);
    const hailForm = byId("hail-form");
    if (hailForm) hailForm.addEventListener("submit", addHail);
    const speakerTestForm = byId("speaker-test-form");
    if (speakerTestForm) speakerTestForm.addEventListener("submit", submitSpeakerTest);
    const talkForm = byId("drone-talk-form");
    if (talkForm) talkForm.addEventListener("submit", sendDroneTalk);
    const talkClear = byId("drone-talk-clear");
    if (talkClear) talkClear.addEventListener("click", clearDroneTalk);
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
            },
            person_rule: Boolean(byId("drone-person-rule") && byId("drone-person-rule").checked)
          },
          timeout: 30000
        });
        if (byId("drone-name")) byId("drone-name").value = "";
        if (byId("drone-endpoint")) byId("drone-endpoint").value = "";
        if (byId("drone-notes")) byId("drone-notes").value = "";
        if (byId("drone-cap-speaker")) byId("drone-cap-speaker").checked = false;
        if (byId("drone-cap-microphone")) byId("drone-cap-microphone").checked = false;
        if (byId("drone-person-rule")) byId("drone-person-rule").checked = false;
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
    const keepOutDrone = byId("keepout-drone");
    if (keepOutDrone) keepOutDrone.addEventListener("change", renderKeepOut);
    const keepOutForm = byId("keepout-form");
    if (keepOutForm) keepOutForm.addEventListener("submit", addKeepOutZone);
    const keepOutPersonSave = byId("keepout-person-save");
    if (keepOutPersonSave) keepOutPersonSave.addEventListener("click", savePersonRule);
    const runScenarios = byId("drones-run-scenarios");
    if (runScenarios) runScenarios.addEventListener("click", runPracticeScenarios);
    const stopAutofly = byId("autofly-stop");
    if (stopAutofly) stopAutofly.addEventListener("click", stopAutoflyRun);
    const swarmForm = byId("swarm-form");
    if (swarmForm) swarmForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("swarm-error", "");
      const pick = byId("swarm-drones");
      const droneIds = pick ? Array.from(pick.selectedOptions || []).map((option) => option.value).filter(Boolean) : [];
      if (droneIds.length < 2) {
        setError("swarm-error", "Pick at least two drones for a swarm.");
        return;
      }
      const button = byId("swarm-create-button");
      setBusy(button, true, "Creating…", "Create swarm");
      try {
        await request("/api/drones/swarm/create", {
          method: "POST",
          body: {
            name: byId("swarm-name") ? byId("swarm-name").value.trim() : "",
            mode: byId("swarm-mode") ? byId("swarm-mode").value : "sync",
            goal: byId("swarm-goal") ? byId("swarm-goal").value.trim() : "",
            drone_ids: droneIds
          },
          timeout: 30000
        });
        if (byId("swarm-name")) byId("swarm-name").value = "";
        if (byId("swarm-goal")) byId("swarm-goal").value = "";
        toast("Swarm created.");
        await loadDrones();
      } catch (error) {
        setError("swarm-error", friendlyApiError(error, "The swarm could not be created."));
      } finally {
        setBusy(button, false, "Creating…", "Create swarm");
      }
    });
    const swarmSaySwarm = byId("swarm-say-swarm");
    if (swarmSaySwarm) swarmSaySwarm.addEventListener("change", syncSwarmSayMembers);
    const swarmSayForm = byId("swarm-say-form");
    if (swarmSayForm) swarmSayForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("swarm-error", "");
      const swarmId = byId("swarm-say-swarm") ? byId("swarm-say-swarm").value : "";
      const droneId = byId("swarm-say-from") ? byId("swarm-say-from").value : "";
      const toId = byId("swarm-say-to") ? byId("swarm-say-to").value : "";
      const text = byId("swarm-say-text") ? byId("swarm-say-text").value.trim() : "";
      if (!swarmId || !droneId) {
        setError("swarm-error", "Create a swarm and pick a member drone first.");
        return;
      }
      if (!text) {
        setError("swarm-error", "Type a message for the swarm.");
        return;
      }
      const body = { swarm_id: swarmId, drone_id: droneId, text: text.slice(0, 240) };
      if (toId) body.to_drone_id = toId;
      const button = byId("swarm-say-button");
      setBusy(button, true, "Sending…", "Send to swarm");
      try {
        await request("/api/drones/swarm/say", { method: "POST", body, timeout: 30000 });
        if (byId("swarm-say-text")) byId("swarm-say-text").value = "";
        toast("Message sent to the swarm.");
        await loadDrones();
      } catch (error) {
        setError("swarm-error", friendlyApiError(error, "The swarm message could not be sent."));
      } finally {
        setBusy(button, false, "Sending…", "Send to swarm");
      }
    });
    const hubHostForm = byId("hub-host-form");
    if (hubHostForm) hubHostForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("drone-hub-error", "");
      const hubId = byId("hub-host-id") ? byId("hub-host-id").value : "phone";
      const droneId = byId("hub-host-drone") ? byId("hub-host-drone").value : "";
      if (!droneId) {
        setError("drone-hub-error", "Give a drone an agent first, then host it on a hub.");
        return;
      }
      const button = byId("hub-host-button");
      setBusy(button, true, "Hosting…", "Host on hub");
      try {
        await request("/api/drones/hub/host", { method: "POST", body: { hub_id: hubId, drone_id: droneId }, timeout: 30000 });
        toast("Agent hosted on the hub with its memory.");
        await loadDrones();
      } catch (error) {
        setError("drone-hub-error", friendlyApiError(error, "The agent could not be hosted on that hub."));
      } finally {
        setBusy(button, false, "Hosting…", "Host on hub");
      }
    });
    const failoverForm = byId("failover-form");
    if (failoverForm) failoverForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("drone-hub-error", "");
      const droneId = byId("failover-drone") ? byId("failover-drone").value : "";
      const target = byId("failover-target") ? byId("failover-target").value : "";
      if (!droneId) {
        setError("drone-hub-error", "Pick a drone with an agent to move.");
        return;
      }
      if (!target) {
        setError("drone-hub-error", "Add a spare drone or free a hub first, then try failover.");
        return;
      }
      const body = { drone_id: droneId, replace: Boolean(byId("failover-replace") && byId("failover-replace").checked) };
      const separator = target.indexOf(":");
      const kind = separator >= 0 ? target.slice(0, separator) : "";
      const value = separator >= 0 ? target.slice(separator + 1) : target;
      if (kind === "hub") body.hub_id = value;
      else body.target_drone_id = value;
      const button = byId("failover-button");
      setBusy(button, true, "Moving…", "Move agent (failover)");
      try {
        await request("/api/drones/agent/failover", { method: "POST", body, timeout: 30000 });
        toast("Agent moved with its latest memory.");
        await loadDrones();
      } catch (error) {
        setError("drone-hub-error", friendlyApiError(error, "The agent could not move to that target."));
      } finally {
        setBusy(button, false, "Moving…", "Move agent (failover)");
      }
    });
    const hubRehomeForm = byId("hub-rehome-form");
    if (hubRehomeForm) hubRehomeForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      setError("drone-hub-error", "");
      const hubId = byId("hub-rehome-hub") ? byId("hub-rehome-hub").value : "phone";
      const droneId = byId("hub-rehome-drone") ? byId("hub-rehome-drone").value : "";
      if (!droneId) {
        setError("drone-hub-error", "Add a spare drone with no agent first.");
        return;
      }
      const button = byId("hub-rehome-button");
      setBusy(button, true, "Moving…", "Move agent to spare drone");
      try {
        await request("/api/drones/hub/rehome", { method: "POST", body: { hub_id: hubId, target_drone_id: droneId }, timeout: 30000 });
        toast("Agent moved from the hub to the spare drone.");
        await loadDrones();
      } catch (error) {
        setError("drone-hub-error", friendlyApiError(error, "The hub agent could not move to that drone."));
      } finally {
        setBusy(button, false, "Moving…", "Move agent to spare drone");
      }
    });
    const hubTalkForm = byId("hub-talk-form");
    if (hubTalkForm) hubTalkForm.addEventListener("submit", sendHubTalk);
    const hubTalkRead = byId("hub-talk-read");
    if (hubTalkRead) hubTalkRead.addEventListener("click", () => {
      const hubId = hubTalkHubId();
      const exchanges = Array.isArray(hubTalkLog[hubId]) ? hubTalkLog[hubId] : [];
      const last = exchanges.length ? exchanges[exchanges.length - 1] : null;
      if (!last || !last.reply) {
        setError("drone-hub-error", "Talk with the hub agent first, then read the reply aloud.");
        return;
      }
      readHubReply(last.reply);
    });
    const hubTalkHub = byId("hub-talk-id");
    if (hubTalkHub) hubTalkHub.addEventListener("change", renderHubTalkLog);
    const hubTalkStop = byId("hub-talk-stop-reading");
    if (hubTalkStop) hubTalkStop.addEventListener("click", stopHubReading);
    const hubTalkClear = byId("hub-talk-clear");
    if (hubTalkClear) hubTalkClear.addEventListener("click", () => {
      hubTalkLog[hubTalkHubId()] = [];
      setError("hub-talk-error", "");
      stopHubReading();
      renderHubTalkLog();
    });
    window.addEventListener("pagehide", stopHubReading);
  };
