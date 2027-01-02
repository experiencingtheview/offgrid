/* OffGrid Command Center: pure helpers for the system web, charts and Scout.
 *
 * No DOM and no network here, so the same file drives the browser UI and the
 * Node checks for layout overlap, chart units, and Scout guide states.
 */
(function (root, factory) {
  "use strict";
  const api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root) root.OffGridSystemWeb = api;
})(typeof window !== "undefined" ? window : null, function () {
  "use strict";

  const SVG_NS = "http" + "://www.w3.org/2000/svg";
  const SYSTEM_ORDER = ["power", "water", "warmth", "security", "learning"];
  const SYSTEM_DEFS = {
    power: {
      id: "power",
      label: "Power",
      blurb: "Solar, house load, battery volts and state of charge.",
      color: "var(--sys-power)"
    },
    water: {
      id: "water",
      label: "Water",
      blurb: "Tank level and the last 7 days of water use.",
      color: "var(--sys-water)"
    },
    warmth: {
      id: "warmth",
      label: "Warmth",
      blurb: "Temperature trend and propane, always as separate readings.",
      color: "var(--sys-warmth)"
    },
    security: {
      id: "security",
      label: "Security",
      blurb: "House arm state and local security checks.",
      color: "var(--sys-security)"
    },
    learning: {
      id: "learning",
      label: "Learning",
      blurb: "Your mission path, level and next topics.",
      color: "var(--sys-learning)"
    }
  };

  const SCOUT_BASE = "./assets/characters/scout/";
  const SCOUT_ASSETS = {
    idle: "scout-master-fixed-eyes.webp",
    teacher: "scout-teacher.webp",
    happy: "scout-thumbs-up.webp",
    celebrating: "scout-expr-celebrating.webp",
    thinking: "scout-expr-confused.webp",
    surprised: "scout-expr-surprised.webp",
    determined: "scout-expr-determined.webp",
    pointing: "scout-pointing.webp",
    solar: "scout-solar.webp",
    water: "scout-water.webp",
    wrench: "scout-wrench.webp",
    sleeping: "scout-sleeping.webp",
    waving: "scout-waving.webp",
    proud: "scout-expr-proud.webp",
    joy: "scout-expr-joy.webp",
    love: "scout-expr-love.webp",
    thirsty: "scout-thirsty.webp",
    mechanic: "scout-costume-mechanic.webp",
    raincoat: "scout-costume-raincoat.webp",
    winter: "scout-costume-winter.webp",
    cowboy: "scout-costume-cowboy.webp",
    teacherCostume: "scout-costume-teacher.webp"
  };

  const VIEW_SCOUT = {
    home: {
      mood: "waving",
      line: "Ask me anything. I can point you to your notes, manuals and lessons."
    },
    control: {
      mood: "pointing",
      line: "This is your home web. Tap a system and I will show its real readings."
    },
    learn: {
      mood: "teacher",
      line: "Pick a short mission. We learn by doing, one small step at a time."
    },
    field: {
      mood: "raincoat",
      line: "Field cards and checklists are ready. Read the first line, then go step by step."
    },
    hub: {
      mood: "wrench",
      line: "Your local hub links peers and companions. Nothing leaves your network."
    },
    security: {
      mood: "determined",
      line: "I watch the checks with you. Arm the house here or on the phone."
    },
    library: {
      mood: "happy",
      line: "Search your manuals and notes. I will show where each answer came from."
    },
    coding: {
      mood: "mechanic",
      line: "Let us work in your workspace. Check the diff before you apply anything."
    },
    system: {
      mood: "thinking",
      line: "This laptop's limits and model live here. No surprises, no auto starts."
    }
  };

  const scoutAssetUrl = (mood) => {
    const file = SCOUT_ASSETS[mood] || SCOUT_ASSETS.idle;
    return SCOUT_BASE + file;
  };

  /* ---------------------------------------------------------------- */
  /* Scout guide                                                      */
  /* ---------------------------------------------------------------- */

  const clip = (value, limit) => {
    const text = String(value === null || value === undefined ? "" : value)
      .replace(/\s+/g, " ")
      .trim();
    const max = limit || 180;
    return text.length > max ? text.slice(0, max - 1).trimEnd() + "…" : text;
  };

  const scoutFor = (input) => {
    const data = input && typeof input === "object" ? input : {};
    let key = "view";
    let mood = "idle";
    let line = "";
    if (data.alert) {
      key = "alert";
      mood = "surprised";
      line = clip(data.alert);
    } else if (data.error) {
      key = "error";
      mood = "surprised";
      line = clip(data.error);
    } else if (data.empty) {
      key = "empty";
      mood = "pointing";
      line = clip(data.empty);
    } else if (data.loading) {
      key = "loading";
      mood = "thinking";
      line = "Scout is checking that now…";
    } else if (data.state === "armed" || data.state === "disarmed") {
      const armed = data.state === "armed";
      key = data.state;
      mood = armed ? "determined" : "idle";
      line = armed
        ? "Scout is on watch. The house is armed."
        : "Scout is home. Tap Arm house to secure it.";
    } else {
      const view = VIEW_SCOUT[data.view] ? data.view : "home";
      key = "view-" + view;
      mood = VIEW_SCOUT[view].mood;
      line = VIEW_SCOUT[view].line;
    }
    if (!line) line = VIEW_SCOUT.home.line;
    return {
      key,
      mood,
      asset: scoutAssetUrl(mood),
      line,
      animated: true
    };
  };

  /* ---------------------------------------------------------------- */
  /* System web layout                                                */
  /* ---------------------------------------------------------------- */

  const RADIAL_MIN_WIDTH = 680;
  const NODE_W = 168;
  const NODE_H = 92;
  const HUB_W = 184;
  const HUB_H = 96;
  const RADIAL_SPOTS = {
    power: [0.5, 0.13],
    water: [0.82, 0.34],
    warmth: [0.23, 0.84],
    security: [0.18, 0.34],
    learning: [0.77, 0.84]
  };

  const webGeometry = (stageWidth) => {
    const width = Math.max(0, Number(stageWidth) || 0);
    if (width < RADIAL_MIN_WIDTH) {
      const rowW = Math.max(160, Math.min(320, width - 16));
      const hub = { x: width / 2, y: 62, w: rowW, h: 72 };
      const nodes = {};
      let top = 124;
      SYSTEM_ORDER.forEach((id) => {
        nodes[id] = { x: width / 2, y: top + 46, w: rowW, h: 92 };
        top += 104;
      });
      return {
        mode: "stack",
        width: width,
        height: top,
        hub: hub,
        nodes: nodes,
        spokes: [],
        rail: { x: width / 2, y1: hub.y + hub.h / 2, y2: top - 58 }
      };
    }
    const stageW = Math.min(width, 1440);
    const stageH = Math.max(520, Math.min(Math.round(stageW * 0.62), 720));
    const hub = { x: stageW / 2, y: stageH / 2, w: HUB_W, h: HUB_H };
    const nodes = {};
    const spokes = [];
    SYSTEM_ORDER.forEach((id) => {
      const spot = RADIAL_SPOTS[id];
      const x = stageW * spot[0];
      const y = stageH * spot[1];
      nodes[id] = { x: x, y: y, w: NODE_W, h: NODE_H };
      spokes.push({ system: id, x1: hub.x, y1: hub.y, x2: x, y2: y });
    });
    return {
      mode: "radial",
      width: stageW,
      height: stageH,
      hub: hub,
      nodes: nodes,
      spokes: spokes,
      rail: null
    };
  };

  const layoutRects = (geometry) => {
    const asRect = (box) => ({
      left: box.x - box.w / 2,
      right: box.x + box.w / 2,
      top: box.y - box.h / 2,
      bottom: box.y + box.h / 2
    });
    const nodes = {};
    SYSTEM_ORDER.forEach((id) => {
      nodes[id] = asRect(geometry.nodes[id]);
    });
    return {
      stage: { left: 0, top: 0, right: geometry.width, bottom: geometry.height },
      hub: asRect(geometry.hub),
      nodes: nodes
    };
  };

  const createWebState = () => ({ mode: "web", selected: "" });

  const selectSystem = (state, id) => {
    const current = state && typeof state === "object" ? state : createWebState();
    const known = id === "hub" || !!SYSTEM_DEFS[id];
    if (!known) return { mode: "web", selected: "" };
    if (current.mode === "web" && current.selected === id) {
      return { mode: "web", selected: "" };
    }
    return { mode: "web", selected: id };
  };

  const setWebMode = (state, mode) => ({
    mode: mode === "dashboard" ? "dashboard" : "web",
    selected: ""
  });

  const visiblePanels = (state) => {
    if (!state || typeof state !== "object") return [];
    if (state.mode === "dashboard") return SYSTEM_ORDER.slice();
    if (state.selected === "hub") return [];
    if (state.selected && SYSTEM_DEFS[state.selected]) return [state.selected];
    return [];
  };

  const maxExpandedPanelCount = SYSTEM_ORDER.length;

  /* ---------------------------------------------------------------- */
  /* Dashboard readings and charts                                    */
  /* ---------------------------------------------------------------- */

  const readingItem = (readings, key) => {
    const source = readings && typeof readings === "object" ? readings : {};
    const item = source[key];
    if (item && typeof item === "object") return item;
    return { available: false, display: "—", value: null, unit: "", label: key };
  };

  const formatReading = (key, readings) => {
    const item = readingItem(readings, key);
    return item.available ? String(item.display || "—") : "—";
  };

  const warmthReadings = (readings) => {
    const indoor = readingItem(readings, "indoor_temp");
    const outdoor = readingItem(readings, "outdoor_temp");
    const propane = readingItem(readings, "propane");
    return [
      {
        id: "indoor_temp",
        label: "Indoor temperature",
        display: indoor.available ? indoor.display : "—",
        unit: indoor.unit || "",
        available: Boolean(indoor.available),
        separate: true
      },
      {
        id: "outdoor_temp",
        label: "Outdoor temperature",
        display: outdoor.available ? outdoor.display : "—",
        unit: outdoor.unit || "",
        available: Boolean(outdoor.available),
        separate: true
      },
      {
        id: "propane",
        label: "Propane level",
        display: propane.available ? propane.display : "—",
        unit: propane.unit || "",
        available: Boolean(propane.available),
        separate: true
      }
    ];
  };

  const nodeSummaries = (input) => {
    const data = input && typeof input === "object" ? input : {};
    const dashboard = data.dashboard && typeof data.dashboard === "object" ? data.dashboard : {};
    const readings = dashboard.readings || {};
    const house = data.house || dashboard.house || {};
    const overview = data.overview && typeof data.overview === "object" ? data.overview : {};
    const solar = readingItem(readings, "solar_w");
    const load = readingItem(readings, "load_w");
    const level = readingItem(readings, "water_level");
    const indoor = readingItem(readings, "indoor_temp");
    const propane = readingItem(readings, "propane");
    const learning = overview.learning && typeof overview.learning === "object" ? overview.learning : {};
    const security = overview.security_summary && typeof overview.security_summary === "object" ? overview.security_summary : {};
    let powerValue = "No readings";
    if (solar.available && load.available) {
      powerValue = solar.display + " solar · " + load.display + " load";
    } else if (solar.available) {
      powerValue = solar.display + " solar";
    } else if (load.available) {
      powerValue = load.display + " load";
    }
    let waterValue = "No reading";
    if (level.available) waterValue = String(level.display || "No reading");
    let warmthValue = "No reading";
    const tempValue = indoor.available
      ? String(indoor.display)
      : "No temperature";
    const propaneValue = propane.available ? "propane " + propane.display : "propane —";
    warmthValue = tempValue + " · " + propaneValue;
    const armed = house && typeof house.armed === "boolean" ? house.armed : null;
    const securityValue = armed === null ? "Checking…" : armed ? "Armed" : "Disarmed";
    let learningValue = "Open Learn";
    if (learning && (learning.level || learning.xp !== undefined)) {
      learningValue = "Level " + Number(learning.level || 1) + " · " + Number(learning.xp || 0) + " XP";
    }
    return {
      power: { primary: powerValue, empty: !solar.available && !load.available },
      water: { primary: waterValue, empty: !level.available },
      warmth: {
        primary: tempValue,
        secondary: propaneValue,
        empty: !indoor.available && !propane.available,
        temperature: indoor.available ? indoor.display : "—",
        propane: propane.available ? propane.display : "—"
      },
      security: { primary: securityValue, secondary: String(security.summary || "").slice(0, 120) },
      learning: { primary: learningValue, secondary: "" },
      connected: Boolean(dashboard.connected),
      historyCount: Array.isArray(dashboard.history) ? dashboard.history.length : 0
    };
  };

  const sampleTime = (sample) => {
    try {
      const raw = String((sample && sample.at) || "");
      const stamp = Date.parse(raw);
      return Number.isFinite(stamp) ? stamp / 1000 : NaN;
    } catch (ignored) {
      return NaN;
    }
  };

  const finiteNumber = (value) => {
    if (value === null || value === undefined || typeof value === "boolean") return NaN;
    const number = Number(value);
    return Number.isFinite(number) ? number : NaN;
  };

  const cleanSamples = (payload) => {
    const history = payload && Array.isArray(payload.history) ? payload.history : [];
    const out = [];
    history.forEach((sample) => {
      if (!sample || typeof sample !== "object") return;
      const time = sampleTime(sample);
      if (!Number.isFinite(time)) return;
      out.push({
        time: time,
        at: String(sample.at || ""),
        solar_w: finiteNumber(sample.solar_w),
        load_w: finiteNumber(sample.load_w),
        battery_v: finiteNumber(sample.battery_v),
        battery_soc: finiteNumber(sample.battery_soc),
        water_level: finiteNumber(sample.water_level),
        water_level_unit: String(sample.water_level_unit || ""),
        water_use: finiteNumber(sample.water_use),
        water_use_unit: String(sample.water_use_unit || ""),
        indoor_temp_c: finiteNumber(sample.indoor_temp_c),
        outdoor_temp_c: finiteNumber(sample.outdoor_temp_c),
        temp_unit: String(sample.temp_unit || ""),
        propane: finiteNumber(sample.propane),
        propane_unit: String(sample.propane_unit || ""),
        humidity: finiteNumber(sample.humidity)
      });
    });
    out.sort((a, b) => a.time - b.time);
    return out;
  };

  const seriesPoints = (samples, pick, windowSeconds, reference) => {
    const points = [];
    samples.forEach((sample) => {
      const value = pick(sample);
      if (!Number.isFinite(value)) return;
      if (windowSeconds && sample.time < reference - windowSeconds) return;
      points.push({ t: sample.time, v: Math.round(value * 100) / 100 });
    });
    return points;
  };

  const celsiusTo = (value, unit) => {
    if (!Number.isFinite(value)) return NaN;
    if (unit === "°F") return value * 9 / 5 + 32;
    return value;
  };

  const dayKey = (seconds) => {
    try {
      const date = new Date(seconds * 1000);
      const month = String(date.getUTCMonth() + 1).padStart(2, "0");
      const day = String(date.getUTCDate()).padStart(2, "0");
      return month + "-" + day;
    } catch (ignored) {
      return String(Math.floor(seconds / 86400));
    }
  };

  const dayStart = (seconds) => Math.floor(seconds / 86400) * 86400;

  const buildChartModels = (payload) => {
    const source = payload && typeof payload === "object" ? payload : {};
    const samples = cleanSamples(source);
    const readings = source.readings || {};
    const reference = samples.length ? samples[samples.length - 1].time : 0;
    const last24 = 24 * 60 * 60;
    const last7 = 7 * 24 * 60 * 60;

    const power = {
      id: "power",
      title: "Solar vs load",
      subtitle: "Last 24 hours",
      xLabel: "Time",
      yLabel: "Power (W)",
      unit: "W",
      series: [
        {
          id: "solar",
          label: "Solar (W)",
          unit: "W",
          points: seriesPoints(samples, (sample) => sample.solar_w, last24, reference)
        },
        {
          id: "load",
          label: "Load (W)",
          unit: "W",
          points: seriesPoints(samples, (sample) => sample.load_w, last24, reference)
        }
      ],
      emptyText: "No solar or load readings yet."
    };
    power.empty = power.series.every((item) => item.points.length === 0);

    const battery = {
      id: "battery",
      title: "Battery volts and state of charge",
      subtitle: "Last 24 hours",
      xLabel: "Time",
      axes: [
        { id: "volts", label: "Volts (V)", unit: "V" },
        { id: "soc", label: "State of charge (%)", unit: "%" }
      ],
      series: [
        {
          id: "battery_v",
          label: "Battery volts (V)",
          unit: "V",
          axis: "volts",
          points: seriesPoints(samples, (sample) => sample.battery_v, last24, reference)
        },
        {
          id: "battery_soc",
          label: "State of charge (%)",
          unit: "%",
          axis: "soc",
          points: seriesPoints(samples, (sample) => sample.battery_soc, last24, reference)
        }
      ],
      emptyText: "No battery volts or state of charge readings yet."
    };
    battery.empty = battery.series.every((item) => item.points.length === 0);

    const latestLevel = samples.slice().reverse().find((sample) => Number.isFinite(sample.water_level) && sample.water_level_unit);
    const levelUnit = (latestLevel && latestLevel.water_level_unit) ||
      (readingItem(readings, "water_level").unit || "%");
    const levelPoints = [];
    const levelSamples = [];
    samples.forEach((sample) => {
      if (!Number.isFinite(sample.water_level)) return;
      if (sample.time < reference - last7) return;
      let value = sample.water_level;
      const unit = sample.water_level_unit || levelUnit;
      if (levelUnit === "gal" && unit === "L") value = value * 0.2641720524;
      else if (levelUnit === "L" && unit === "gal") value = value / 0.2641720524;
      levelPoints.push({ t: sample.time, v: Math.round(value * 10) / 10 });
      levelSamples.push({ time: sample.time, value: value });
    });

    const measuredUse = [];
    samples.forEach((sample) => {
      if (!Number.isFinite(sample.water_use)) return;
      if (sample.time < reference - last7) return;
      measuredUse.push({ time: sample.time, value: sample.water_use });
    });
    let usePoints = [];
    const latestUse = samples.slice().reverse().find((sample) => Number.isFinite(sample.water_use) && sample.water_use_unit);
    const measuredUseUnit = (latestUse && latestUse.water_use_unit) || readingItem(readings, "water_use").unit || "gal";
    let useUnit = measuredUseUnit + "/day";
    let useEstimated = false;
    if (measuredUse.length) {
      const buckets = {};
      measuredUse.forEach((item) => {
        const key = dayKey(item.time);
        if (buckets[key] === undefined) buckets[key] = { start: dayStart(item.time), value: item.value };
        else buckets[key].value = Math.max(buckets[key].value, item.value);
      });
      usePoints = Object.keys(buckets).sort().map((key) => ({
        t: buckets[key].start + 12 * 60 * 60,
        label: key,
        v: Math.round(buckets[key].value * 10) / 10
      }));
    } else if (levelSamples.length >= 2) {
      const buckets = {};
      for (let index = 1; index < levelSamples.length; index += 1) {
        const previous = levelSamples[index - 1];
        const current = levelSamples[index];
        const key = dayKey(current.time);
        if (!buckets[key]) buckets[key] = { start: dayStart(current.time), drop: 0, last: previous.value };
        const drop = buckets[key].last - current.value;
        if (drop > 0) buckets[key].drop += drop;
        buckets[key].last = current.value;
      }
      const keys = Object.keys(buckets).sort();
      if (keys.length) {
        usePoints = keys.map((key) => ({
          t: buckets[key].start + 12 * 60 * 60,
          label: key,
          v: Math.round(buckets[key].drop * 10) / 10
        }));
        useEstimated = true;
        useUnit = levelUnit + "/day";
      }
    }
    const hasLevel = levelPoints.length > 0;
    const levelLabel = hasLevel ? "Tank level (" + levelUnit + ")" : "";
    const useLabel = useEstimated
      ? "Estimated use (" + useUnit + ")"
      : (usePoints.length ? "Use (" + useUnit + ")" : "");
    const water = {
      id: "water",
      title: "Water tank level and 7-day use",
      subtitle: "Last 7 days",
      xLabel: "Day",
      level: {
        label: levelLabel,
        unit: levelUnit,
        points: levelPoints,
        available: hasLevel
      },
      use: {
        label: useLabel,
        unit: useUnit,
        points: usePoints,
        estimated: useEstimated
      },
      note: useEstimated
        ? "Use is estimated from recorded tank level drops."
        : (usePoints.length ? "Use comes from a measured water use reading." : ""),
      emptyText: "No water tank level or water use readings yet."
    };
    water.empty = levelPoints.length === 0 && usePoints.length === 0;

    const indoorReading = readingItem(readings, "indoor_temp");
    const outdoorReading = readingItem(readings, "outdoor_temp");
    const tempUnit =
      indoorReading.unit || outdoorReading.unit ||
      latestTempUnit(samples) || "°F";
    const temperature = {
      id: "temperature",
      title: "Temperature trend",
      subtitle: "Last 24 hours",
      xLabel: "Time",
      yLabel: "Temperature (" + tempUnit + ")",
      unit: tempUnit,
      series: [
        {
          id: "indoor_temp",
          label: "Indoor (" + tempUnit + ")",
          unit: tempUnit,
          points: seriesPoints(
            samples,
            (sample) => Number.isFinite(sample.indoor_temp_c) ? celsiusTo(sample.indoor_temp_c, tempUnit) : NaN,
            last24,
            reference
          )
        },
        {
          id: "outdoor_temp",
          label: "Outdoor (" + tempUnit + ")",
          unit: tempUnit,
          points: seriesPoints(
            samples,
            (sample) => Number.isFinite(sample.outdoor_temp_c) ? celsiusTo(sample.outdoor_temp_c, tempUnit) : NaN,
            last24,
            reference
          )
        }
      ],
      emptyText: "No temperature trend readings yet."
    };
    temperature.empty = temperature.series.every((item) => item.points.length === 0);

    return {
      power: power,
      battery: battery,
      water: water,
      temperature: temperature,
      propane: readingItem(readings, "propane"),
      samples: samples.length
    };
  };

  const latestTempUnit = (samples) => {
    for (let index = samples.length - 1; index >= 0; index -= 1) {
      if (samples[index].temp_unit) return samples[index].temp_unit;
    }
    return "";
  };

  const chartsForSystem = (systemId) => {
    if (systemId === "power") return ["power", "battery"];
    if (systemId === "water") return ["water"];
    if (systemId === "warmth") return ["temperature"];
    return [];
  };

  const systemDetails = (input) => {
    const data = input && typeof input === "object" ? input : {};
    const dashboard = data.dashboard && typeof data.dashboard === "object" ? data.dashboard : {};
    const readings = dashboard.readings || {};
    const house = data.house || dashboard.house || {};
    const overview = data.overview && typeof data.overview === "object" ? data.overview : {};
    const securitySummary = overview.security_summary && typeof overview.security_summary === "object"
      ? overview.security_summary
      : {};
    const learning = overview.learning && typeof overview.learning === "object" ? overview.learning : {};
    const plan = Array.isArray(learning.plan) ? learning.plan.slice(0, 3) : [];
    return {
      power: {
        id: "power",
        label: "Power",
        readings: [
          readingItem(readings, "solar_w"),
          readingItem(readings, "load_w"),
          readingItem(readings, "battery_v"),
          readingItem(readings, "battery_soc")
        ],
        chartIds: chartsForSystem("power"),
        note: "Solar and load share watts. Battery volts and state of charge have their own scales."
      },
      water: {
        id: "water",
        label: "Water",
        readings: [readingItem(readings, "water_level"), readingItem(readings, "water_use")],
        chartIds: chartsForSystem("water"),
        note: "Tank level and 7-day use use the recorded real units."
      },
      warmth: {
        id: "warmth",
        label: "Warmth",
        readings: warmthReadings(readings),
        chartIds: chartsForSystem("warmth"),
        note: "Temperature and propane are always separate readings, never one combined percentage."
      },
      security: {
        id: "security",
        label: "Security",
        armed: typeof house.armed === "boolean" ? house.armed : false,
        armedLabel: typeof house.armed === "boolean" ? (house.armed ? "Armed" : "Disarmed") : "Checking…",
        changedAt: String(house.changed_at || ""),
        changedBy: String(house.changed_by || ""),
        summary: String(securitySummary.summary || "Local checks only. Nothing is uploaded."),
        overall: String(securitySummary.overall || "checking"),
        chartIds: [],
        note: "The same armed state shows on the phone companion."
      },
      learning: {
        id: "learning",
        label: "Learning",
        xp: Number(learning.xp || 0),
        level: Number(learning.level || 1),
        levelTitle: String(learning.level_title || "Novice"),
        streakDays: Number(learning.streak_days || 0),
        dueReviews: Array.isArray(learning.due_reviews) ? learning.due_reviews.length : 0,
        nextTopics: plan.map((item) => ({
          title: String(item.title || item.topic_title || item.topic_id || "Mission"),
          domain: String(item.domain || ""),
          mastery: Math.round((Number(item.mastery) || 0) * 100)
        })),
        chartIds: [],
        note: "Open Learn to continue your mission path."
      }
    };
  };

  const dashboardHeadline = (input) => {
    const data = input && typeof input === "object" ? input : {};
    const dashboard = data.dashboard && typeof data.dashboard === "object" ? data.dashboard : {};
    if (dashboard.history_warning) return String(dashboard.history_warning);
    if (!dashboard.connected) {
      return String(dashboard.message || "Connect Home Assistant in Studio to see real readings.");
    }
    const samples = Array.isArray(dashboard.history) ? dashboard.history.length : 0;
    if (samples === 0) {
      return "Scout is collecting real samples. Leave this page open and check back.";
    }
    return "Real readings from Home Assistant. Charts use recorded samples with their real units.";
  };

  return {
    SVG_NS: SVG_NS,
    SYSTEM_ORDER: SYSTEM_ORDER,
    SYSTEM_DEFS: SYSTEM_DEFS,
    SCOUT_BASE: SCOUT_BASE,
    SCOUT_ASSETS: SCOUT_ASSETS,
    VIEW_SCOUT: VIEW_SCOUT,
    RADIAL_MIN_WIDTH: RADIAL_MIN_WIDTH,
    maxExpandedPanelCount: maxExpandedPanelCount,
    scoutAssetUrl: scoutAssetUrl,
    scoutFor: scoutFor,
    webGeometry: webGeometry,
    layoutRects: layoutRects,
    createWebState: createWebState,
    selectSystem: selectSystem,
    setWebMode: setWebMode,
    visiblePanels: visiblePanels,
    readingItem: readingItem,
    formatReading: formatReading,
    warmthReadings: warmthReadings,
    nodeSummaries: nodeSummaries,
    buildChartModels: buildChartModels,
    chartsForSystem: chartsForSystem,
    systemDetails: systemDetails,
    dashboardHeadline: dashboardHeadline,
    clip: clip
  };
});
