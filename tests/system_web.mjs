import assert from "node:assert/strict";
import { access } from "node:fs/promises";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import path from "node:path";

const require = createRequire(import.meta.url);
const web = require("../offgrid/web/control/system-web.js");
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const scoutDir = path.join(root, "offgrid", "web", "assets", "characters", "scout");

const overlaps = (a, b) =>
  a.left < b.right - 1e-6 &&
  a.right > b.left + 1e-6 &&
  a.top < b.bottom - 1e-6 &&
  a.bottom > b.top + 1e-6;

// Liang-Barsky clip of segment p1->p2 against an open interior rectangle.
const segmentEntersRect = (x1, y1, x2, y2, rect) => {
  const pad = 1;
  const left = rect.left + pad;
  const right = rect.right - pad;
  const top = rect.top + pad;
  const bottom = rect.bottom - pad;
  if (left >= right || top >= bottom) return false;
  const dx = x2 - x1;
  const dy = y2 - y1;
  let t0 = 0;
  let t1 = 1;
  const clips = [
    [-dx, x1 - left],
    [dx, right - x1],
    [-dy, y1 - top],
    [dy, bottom - y1],
  ];
  for (const [p, q] of clips) {
    if (Math.abs(p) < 1e-9) {
      if (q <= 0) return false;
    } else {
      const r = q / p;
      if (p < 0) {
        if (r > t1) return false;
        if (r > t0) t0 = r;
      } else {
        if (r < t0) return false;
        if (r < t1) t1 = r;
      }
    }
  }
  return t1 - t0 > 1e-6;
};

// 1. Geometry: no overlap at any width, nodes stay in bounds.
const stackedWidths = [240, 320, 390, 480, 560, 640, 679];
const radialWidths = [680, 720, 768, 820, 900, 1024, 1280, 1440, 1600];
for (const width of stackedWidths) {
  const geometry = web.webGeometry(width);
  assert.equal(geometry.mode, "stack", `width ${width} must stack`);
  const rects = web.layoutRects(geometry);
  const boxes = [rects.hub, ...Object.values(rects.nodes)];
  assert.equal(boxes.length, 6);
  for (const box of boxes) {
    assert.ok(box.left >= -1e-6, `stack box left ${box.left} at ${width}`);
    assert.ok(box.right <= width + 1e-6, `stack box right ${box.right} at ${width}`);
    assert.ok(box.bottom <= geometry.height + 1e-6, `stack box bottom ${box.bottom} at ${width}`);
  }
  for (let i = 0; i < boxes.length; i += 1) {
    for (let j = i + 1; j < boxes.length; j += 1) {
      assert.equal(overlaps(boxes[i], boxes[j]), false, `stack overlap at ${width} (${i},${j})`);
    }
  }
  assert.deepEqual(geometry.spokes, []);
}
for (const width of radialWidths) {
  const geometry = web.webGeometry(width);
  assert.equal(geometry.mode, "radial", `width ${width} must be radial`);
  assert.equal(geometry.height >= 520 && geometry.height <= 720, true);
  assert.equal(geometry.width <= 1440, true);
  const rects = web.layoutRects(geometry);
  const stage = rects.stage;
  const boxes = [rects.hub, ...Object.values(rects.nodes)];
  for (const box of boxes) {
    assert.ok(box.left >= stage.left - 1e-6, `radial box left at ${width}`);
    assert.ok(box.right <= stage.right + 1e-6, `radial box right at ${width}`);
    assert.ok(box.top >= stage.top - 1e-6, `radial box top at ${width}`);
    assert.ok(box.bottom <= stage.bottom + 1e-6, `radial box bottom at ${width}`);
  }
  for (let i = 0; i < boxes.length; i += 1) {
    for (let j = i + 1; j < boxes.length; j += 1) {
      assert.equal(overlaps(boxes[i], boxes[j]), false, `radial overlap at ${width} (${i},${j})`);
    }
  }
  assert.equal(geometry.spokes.length, web.SYSTEM_ORDER.length);
  for (const spoke of geometry.spokes) {
    assert.ok(Math.abs(spoke.x1 - geometry.hub.x) < 1e-6);
    assert.ok(Math.abs(spoke.y1 - geometry.hub.y) < 1e-6);
    const node = geometry.nodes[spoke.system];
    assert.ok(Math.abs(spoke.x2 - node.x) < 1e-6);
    assert.ok(Math.abs(spoke.y2 - node.y) < 1e-6);
    for (const [id, rect] of Object.entries(rects.nodes)) {
      if (id === spoke.system) continue;
      assert.equal(
        segmentEntersRect(spoke.x1, spoke.y1, spoke.x2, spoke.y2, rect),
        false,
        `spoke ${spoke.system} crosses node ${id} at ${width}`,
      );
    }
  }
}
// Spokes meet only at the hub center: no two spokes cross elsewhere.
for (const width of radialWidths) {
  const geometry = web.webGeometry(width);
  for (let i = 0; i < geometry.spokes.length; i += 1) {
    for (let j = i + 1; j < geometry.spokes.length; j += 1) {
      const a = geometry.spokes[i];
      const b = geometry.spokes[j];
      const rx = a.x2 - a.x1;
      const ry = a.y2 - a.y1;
      const sx = b.x2 - b.x1;
      const sy = b.y2 - b.y1;
      const cross = rx * sy - ry * sx;
      if (Math.abs(cross) < 1e-9) continue;
      const t = ((b.x1 - a.x1) * sy - (b.y1 - a.y1) * sx) / cross;
      const u = ((b.x1 - a.x1) * ry - (b.y1 - a.y1) * rx) / cross;
      if (t > 1e-6 && u > 1e-6) {
        assert.fail(`spokes ${a.system}/${b.system} cross at ${width}`);
      }
    }
  }
}

// 2. Tap-expand in place and Full Dashboard shows all five.
let state = web.createWebState();
assert.deepEqual(web.visiblePanels(state), []);
state = web.selectSystem({ mode: "web", selected: "" }, "power");
assert.deepEqual(state, { mode: "web", selected: "power" });
assert.deepEqual(web.visiblePanels(state), ["power"]);
let next = web.selectSystem(state, "water");
assert.deepEqual(web.visiblePanels(next), ["water"]);
next = web.selectSystem(next, "water");
assert.deepEqual(next, { mode: "web", selected: "" });
assert.deepEqual(web.visiblePanels(next), []);
next = web.selectSystem({ mode: "web", selected: "" }, "hub");
assert.equal(next.selected, "hub");
assert.deepEqual(web.visiblePanels(next), []);
assert.deepEqual(web.selectSystem({ mode: "web", selected: "power" }, "bogus"), {
  mode: "web",
  selected: "",
});
const dashboard = web.setWebMode({ mode: "web", selected: "power" }, "dashboard");
assert.deepEqual(dashboard, { mode: "dashboard", selected: "" });
assert.deepEqual(web.visiblePanels(dashboard), web.SYSTEM_ORDER);
assert.equal(web.SYSTEM_ORDER.length, 5);
assert.equal(web.maxExpandedPanelCount, 5);
assert.deepEqual(web.SYSTEM_ORDER, ["power", "water", "warmth", "security", "learning"]);

// 3. Charts carry real units and honest empty states.
const payload = {
  connected: true,
  house: { armed: true, label: "Armed" },
  readings: {
    solar_w: { available: true, display: "3200 W", unit: "W", value: 3200 },
    load_w: { available: true, display: "1500 W", unit: "W", value: 1500 },
    battery_v: { available: true, display: "12.8 V", unit: "V", value: 12.8 },
    battery_soc: { available: true, display: "87%", unit: "%", value: 87 },
    water_level: { available: true, display: "95 gal", unit: "gal", value: 95 },
    water_use: { available: true, display: "12 gal", unit: "gal", value: 12 },
    indoor_temp: { available: true, display: "70 °F", unit: "°F", value: 70 },
    outdoor_temp: { available: true, display: "45 °F", unit: "°F", value: 45 },
    propane: { available: true, display: "60%", unit: "%", value: 60 },
  },
  history: [
    {
      at: "2026-01-01T00:00:00Z",
      solar_w: 1200,
      load_w: 900,
      battery_v: 12.1,
      battery_soc: 55,
      water_level: 100,
      water_level_unit: "gal",
      water_use: 10,
      water_use_unit: "gal",
      indoor_temp_c: 20,
      outdoor_temp_c: 5,
      temp_unit: "°C",
      propane: 60,
      propane_unit: "%",
    },
    {
      at: "2026-01-01T06:00:00Z",
      solar_w: 2400,
      load_w: 1100,
      battery_v: 12.8,
      battery_soc: 70,
      water_level: 95,
      water_level_unit: "gal",
      water_use: 12,
      water_use_unit: "gal",
      indoor_temp_c: 21,
      outdoor_temp_c: 6,
      temp_unit: "°C",
      propane: 58,
      propane_unit: "%",
    },
  ],
};
const models = web.buildChartModels(payload);
assert.equal(models.samples, 2);
assert.equal(models.power.empty, false);
assert.equal(models.power.yLabel, "Power (W)");
assert.equal(models.power.unit, "W");
assert.match(models.power.title, /Solar vs load/i);
assert.deepEqual(models.power.series.map((s) => s.label), ["Solar (W)", "Load (W)"]);
assert.deepEqual(models.power.series[0].points.map((p) => p.v), [1200, 2400]);
assert.deepEqual(models.power.series[1].points.map((p) => p.v), [900, 1100]);

assert.equal(models.battery.empty, false);
assert.deepEqual(models.battery.axes.map((a) => a.label), ["Volts (V)", "State of charge (%)"]);
assert.deepEqual(models.battery.axes.map((a) => a.unit), ["V", "%"]);
assert.deepEqual(models.battery.series.map((s) => s.id), ["battery_v", "battery_soc"]);
assert.deepEqual(models.battery.series.map((s) => s.axis), ["volts", "soc"]);
assert.equal(models.battery.series[0].points[1].v, 12.8);
assert.equal(models.battery.series[1].points[1].v, 70);

assert.equal(models.water.empty, false);
assert.match(models.water.title, /Water tank level and 7-day use/i);
assert.equal(models.water.level.label, "Tank level (gal)");
assert.equal(models.water.level.unit, "gal");
assert.match(models.water.use.label, /gal\/day/);
assert.equal(models.water.use.estimated, false);
assert.deepEqual(models.water.level.points.map((p) => p.v), [100, 95]);
assert.equal(models.water.use.points.length >= 1, true);

assert.equal(models.temperature.empty, false);
assert.equal(models.temperature.yLabel, "Temperature (°F)");
assert.deepEqual(models.temperature.series.map((s) => s.label), ["Indoor (°F)", "Outdoor (°F)"]);
assert.ok(Math.abs(models.temperature.series[1].points[0].v - 41) < 0.05);
assert.ok(Math.abs(models.temperature.series[0].points[1].v - 69.8) < 0.05);
assert.equal(models.propane.available, true);
assert.equal(models.propane.display, "60%");

const estimated = web.buildChartModels({
  readings: { water_level: { available: true, display: "50%", unit: "%", value: 50 } },
  history: [
    { at: "2026-01-01T00:00:00Z", water_level: 100, water_level_unit: "%" },
    { at: "2026-01-02T00:00:00Z", water_level: 80, water_level_unit: "%" },
  ],
});
assert.equal(estimated.water.use.estimated, true);
assert.equal(estimated.water.use.unit, "%/day");
assert.match(estimated.water.use.label, /Estimated use/);
assert.match(estimated.water.note, /estimated from recorded tank level drops/i);

const liters = web.buildChartModels({
  readings: { water_level: { available: true, display: "42.3 gal", unit: "gal", value: 42.3 } },
  history: [
    { at: "2026-01-01T00:00:00Z", water_level: 200, water_level_unit: "L" },
    { at: "2026-01-02T00:00:00Z", water_level: 180, water_level_unit: "L" },
    { at: "2026-01-03T00:00:00Z", water_level: 160, water_level_unit: "L" },
  ],
});
assert.equal(liters.water.level.label, "Tank level (L)");
assert.equal(liters.water.use.estimated, true);
assert.equal(liters.water.use.unit, "L/day");
assert.equal(liters.water.use.label, "Estimated use (L/day)");
assert.deepEqual(liters.water.use.points.map((p) => p.v), [20, 20]);

const useOnly = web.buildChartModels({
  readings: {},
  history: [
    { at: "2026-01-01T00:00:00Z", water_use: 9, water_use_unit: "gal" },
    { at: "2026-01-02T00:00:00Z", water_use: 11, water_use_unit: "gal" },
  ],
});
assert.equal(useOnly.water.empty, false);
assert.equal(useOnly.water.level.label, "");
assert.equal(useOnly.water.level.points.length, 0);
assert.equal(useOnly.water.use.label, "Use (gal/day)");
assert.equal(useOnly.water.use.points.length, 2);
assert.equal(/Tank level/.test(JSON.stringify(useOnly.water)), false);

const emptyModels = web.buildChartModels({});
assert.equal(emptyModels.samples, 0);
for (const name of ["power", "battery", "water", "temperature"]) {
  assert.equal(emptyModels[name].empty, true, `${name} empty state`);
  assert.ok(emptyModels[name].emptyText.length > 0);
  const points = (emptyModels[name].series || []).flatMap((s) => s.points || []);
  const extra = emptyModels[name].level ? emptyModels[name].level.points : [];
  const use = emptyModels[name].use ? emptyModels[name].use.points : [];
  assert.equal(points.length + extra.length + use.length, 0);
}
assert.equal(emptyModels.propane.available, false);

// 4. Temperature and propane stay separate, never a combined percentage.
const separate = web.warmthReadings(payload.readings);
assert.deepEqual(separate.map((item) => item.id), ["indoor_temp", "outdoor_temp", "propane"]);
for (const item of separate) assert.equal(item.separate, true);
assert.equal(separate[0].display, "70 °F");
assert.equal(separate[1].display, "45 °F");
assert.equal(separate[2].display, "60%");
const detailSet = web.systemDetails({ dashboard: payload });
const summarySet = web.nodeSummaries({ dashboard: payload });
const keyNames = new Set();
const collectKeys = (value) => {
  if (Array.isArray(value)) value.forEach(collectKeys);
  else if (value && typeof value === "object") {
    for (const [key, item] of Object.entries(value)) {
      keyNames.add(key);
      collectKeys(item);
    }
  }
};
collectKeys({ warmth: separate, details: detailSet, summaries: summarySet });
for (const key of keyNames) {
  assert.equal(/score|combined|warmth_?percent|warmth_?percentage/i.test(key), false, `merged key ${key}`);
}
assert.equal(detailSet.warmth.readings.some((item) => item.id === "propane" && item.unit === "%"), true);
assert.equal(detailSet.warmth.readings.some((item) => item.id === "indoor_temp" && item.unit === "°F"), true);

const summaries = web.nodeSummaries({ dashboard: payload, house: payload.house });
assert.equal(summaries.power.primary, "3200 W solar · 1500 W load");
assert.equal(summaries.water.primary, "95 gal");
assert.equal(summaries.warmth.primary, "70 °F");
assert.equal(summaries.warmth.secondary, "propane 60%");
assert.equal(summaries.security.primary, "Armed");
assert.equal(summaries.connected, true);
assert.equal(summaries.historyCount, 2);
assert.equal(summaries.warmth.temperature, "70 °F");
assert.equal(summaries.warmth.propane, "60%");

const disconnected = web.nodeSummaries({
  dashboard: { connected: false, readings: {} },
  house: { armed: false, label: "Disarmed" },
});
assert.equal(disconnected.power.primary, "No readings");
assert.equal(disconnected.water.primary, "No reading");
assert.equal(disconnected.warmth.primary, "No temperature");
assert.equal(disconnected.security.primary, "Disarmed");

const details = web.systemDetails({
  dashboard: payload,
  overview: {
    learning: { xp: 120, level: 2, level_title: "Apprentice", streak_days: 3, plan: [{ title: "Solar basics", domain: "electrical" }] },
    security_summary: { summary: "All local checks pass.", overall: "pass" },
  },
});
assert.deepEqual(details.power.chartIds, ["power", "battery"]);
assert.deepEqual(details.water.chartIds, ["water"]);
assert.deepEqual(details.warmth.chartIds, ["temperature"]);
assert.deepEqual(details.security.chartIds, []);
assert.deepEqual(details.learning.chartIds, []);
assert.equal(details.warmth.readings.length, 3);
assert.equal(details.security.armedLabel, "Armed");
assert.equal(details.security.changedBy || "", "");
assert.equal(details.learning.levelTitle, "Apprentice");
assert.equal(details.learning.nextTopics[0].title, "Solar basics");

assert.match(web.dashboardHeadline({ dashboard: { connected: false, message: "Connect Home Assistant in Studio." } }), /Connect Home Assistant/);
assert.match(web.dashboardHeadline({ dashboard: { connected: true, history: [] } }), /collecting real samples/i);
assert.match(web.dashboardHeadline({ dashboard: { connected: true, history: [{ at: "2026-01-01T00:00:00Z" }] } }), /Real readings from Home Assistant/);
assert.equal(web.dashboardHeadline({ dashboard: { history_warning: "History file is not safe." } }), "History file is not safe.");

// 5. Scout is present for every view and every guided state.
const viewKeys = Object.keys(web.VIEW_SCOUT);
assert.equal(viewKeys.length, 9);
for (const view of viewKeys) {
  const info = web.scoutFor({ view });
  assert.equal(info.animated, true, `scout ${view} animated`);
  assert.equal(info.key, "view-" + view);
  assert.ok(info.line.length > 10, `scout ${view} line`);
  assert.ok(web.SCOUT_ASSETS[info.mood], `scout ${view} mood asset`);
}
const states = [
  { input: { alert: "Backup is old." }, key: "alert" },
  { input: { error: "The local service did not answer." }, key: "error" },
  { input: { empty: "No notes yet." }, key: "empty" },
  { input: { loading: true }, key: "loading" },
  { input: { state: "armed" }, key: "armed" },
  { input: { state: "disarmed" }, key: "disarmed" },
];
for (const entry of states) {
  const info = web.scoutFor(entry.input);
  assert.equal(info.key, entry.key);
  assert.equal(info.animated, true);
  assert.ok(info.mood && web.SCOUT_ASSETS[info.mood]);
  assert.ok(info.line.length > 5);
  assert.match(info.asset, /^\.\/assets\/characters\/scout\/scout-[a-z0-9-]+\.webp$/);
  const file = path.join(root, "offgrid", "web", info.asset.replace(/^\.\//, ""));
  await access(file);
}
assert.match(web.scoutFor({ view: "nope" }).line, /Ask me anything/);
assert.equal(web.scoutAssetUrl("bogus"), web.scoutAssetUrl("idle"));
assert.equal(web.clip("  a   b  ", 10), "a b");
assert.equal(web.clip("abcdefghijklmnop", 8).length <= 8, true);
for (const mood of Object.keys(web.SCOUT_ASSETS)) {
  await access(path.join(scoutDir, web.SCOUT_ASSETS[mood]));
}

process.stdout.write("system_web.mjs: all checks passed\n");
