/* OffGrid Command Center: system web, full dashboard and the Scout guide. */
"use strict";

const OFFGRID_WEB = window.OffGridSystemWeb;
const WEB_MOODS = {
  power: "solar",
  water: "water",
  warmth: "winter",
  security: "determined",
  learning: "teacher"
};

const svgNode = (tag, attrs, text) => {
  const node = document.createElementNS(OFFGRID_WEB.SVG_NS, tag);
  const options = attrs || {};
  Object.keys(options).forEach((key) => {
    if (options[key] !== undefined && options[key] !== null) {
      node.setAttribute(key, String(options[key]));
    }
  });
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
};

const webChartColors = {
  solar: "chart-solar",
  load: "chart-load",
  battery_v: "chart-battery-v",
  battery_soc: "chart-soc",
  indoor_temp: "chart-temp-in",
  outdoor_temp: "chart-temp-out"
};

const formatChartTick = (value, decimals) => {
  const number = Number(value);
  if (!Number.isFinite(number)) return "";
  const places = Number.isInteger(decimals) ? decimals : (Math.abs(number) >= 100 ? 0 : 1);
  const text = (Math.abs(number) < 1e-9 ? 0 : number).toFixed(places);
  return text === "-0" ? (0).toFixed(places) : text;
};

const formatChartTime = (seconds, days) => {
  try {
    const date = new Date(seconds * 1000);
    const hours = String(date.getHours()).padStart(2, "0");
    const minutes = String(date.getMinutes()).padStart(2, "0");
    if (days) {
      const month = String(date.getMonth() + 1).padStart(2, "0");
      const day = String(date.getDate()).padStart(2, "0");
      return month + "-" + day;
    }
    return hours + ":" + minutes;
  } catch (ignored) {
    return "";
  }
};

const CHART_NICE_FACTORS = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10];

const chartNiceStep = (rough) => {
  if (!Number.isFinite(rough) || rough <= 0) return 1;
  const exponent = Math.floor(Math.log10(rough));
  const fraction = rough / Math.pow(10, exponent);
  let factor = CHART_NICE_FACTORS[CHART_NICE_FACTORS.length - 1];
  for (let index = 0; index < CHART_NICE_FACTORS.length; index += 1) {
    if (CHART_NICE_FACTORS[index] >= fraction - 1e-9) {
      factor = CHART_NICE_FACTORS[index];
      break;
    }
  }
  return factor * Math.pow(10, exponent);
};

const chartStepDecimals = (step) => {
  for (let decimals = 0; decimals <= 4; decimals += 1) {
    const scaled = step * Math.pow(10, decimals);
    if (Math.abs(scaled - Math.round(scaled)) < 1e-6) return decimals;
  }
  return 4;
};

const chartScale = (points, options) => {
  const opts = options || {};
  let min = Infinity;
  let max = -Infinity;
  points.forEach((point) => {
    const value = Number(point.v);
    if (!Number.isFinite(value)) return;
    if (value < min) min = value;
    if (value > max) max = value;
  });
  if (!Number.isFinite(min) || !Number.isFinite(max)) return null;
  if (opts.zeroFloor && min >= 0) min = 0;
  if (min === max) {
    if (opts.zeroFloor && min === 0) max = 4;
    else {
      const pad = Math.max(Math.abs(min) * 0.05, 0.5);
      min -= pad;
      max += pad;
      if (opts.zeroFloor && min < 0) min = 0;
    }
  }
  const step = chartNiceStep((max - min) / 4);
  const niceMin = Math.floor(min / step + 1e-9) * step;
  const niceMax = Math.ceil(max / step - 1e-9) * step;
  const intervals = Math.max(1, Math.round((niceMax - niceMin) / step));
  return {
    min: niceMin,
    max: niceMax,
    step: step,
    intervals: intervals,
    decimals: chartStepDecimals(step)
  };
};

const alignChartScales = (leftScale, rightScale) => {
  if (!leftScale || !rightScale) return [leftScale, rightScale];
  const intervals = Math.max(leftScale.intervals, rightScale.intervals);
  const extend = (scale) => (scale.intervals === intervals
    ? scale
    : { min: scale.min, max: scale.min + intervals * scale.step, step: scale.step, intervals: intervals, decimals: scale.decimals });
  return [extend(leftScale), extend(rightScale)];
};

const buildChartSvg = (model) => {
  const width = 520;
  const height = 240;
  const dual = Boolean(model.axes) || model.id === "water";
  const margin = { left: 58, right: dual ? 58 : 20, top: 28, bottom: 36 };
  const plotW = width - margin.left - margin.right;
  const plotH = height - margin.top - margin.bottom;
  const svg = svgNode("svg", {
    viewBox: "0 0 " + width + " " + height,
    role: "img",
    class: "chart-svg chart-" + model.id,
    preserveAspectRatio: "xMidYMid meet"
  });
  const describe = [];
  svg.appendChild(svgNode("title", {}, model.title + " with real units"));
  if (model.id === "water") {
    describe.push([model.level.label, model.use.label].filter(Boolean).join(" and "));
  } else if (model.axes) {
    describe.push(model.series.map((item) => item.label).join(" and "));
  } else {
    describe.push(model.yLabel);
    describe.push(model.series.map((item) => item.label).join(" and "));
  }
  svg.appendChild(svgNode("desc", {}, describe.filter(Boolean).join(". ")));

  let leftSeries = [];
  let rightSeries = [];
  let leftTitle = model.yLabel || "";
  let rightTitle = "";
  if (model.id === "water") {
    leftSeries = (model.level.points || []).length
      ? [{ id: "water_level", label: model.level.label, unit: model.level.unit, points: model.level.points, kind: "line" }]
      : [];
    rightSeries = (model.use.points || []).length
      ? [{ id: "water_use", label: model.use.label, unit: model.use.unit, points: model.use.points, kind: "bar" }]
      : [];
    leftTitle = model.level.points && model.level.points.length ? model.level.label : "";
    rightTitle = model.use.points && model.use.points.length ? model.use.label : "";
  } else if (model.axes) {
    leftSeries = model.series.filter((item) => item.axis === "volts" || item.axis === "left");
    rightSeries = model.series.filter((item) => item.axis === "soc" || item.axis === "right");
    leftTitle = (model.axes[0] && model.axes[0].label) || "";
    rightTitle = (model.axes[1] && model.axes[1].label) || "";
  } else {
    leftSeries = model.series.slice();
  }

  const allPoints = [];
  leftSeries.concat(rightSeries).forEach((series) => {
    (series.points || []).forEach((point) => allPoints.push(point));
  });
  if (!allPoints.length) return svg;
  let minTime = Infinity;
  let maxTime = -Infinity;
  allPoints.forEach((point) => {
    if (point.t < minTime) minTime = point.t;
    if (point.t > maxTime) maxTime = point.t;
  });
  if (!Number.isFinite(minTime) || !Number.isFinite(maxTime)) return svg;
  const days = model.id === "water";
  if (minTime === maxTime) {
    const pad = days ? 12 * 60 * 60 : 30 * 60;
    minTime -= pad;
    maxTime += pad;
  }
  const leftPoints = [];
  leftSeries.forEach((series) => (series.points || []).forEach((point) => leftPoints.push(point)));
  const rightPoints = [];
  rightSeries.forEach((series) => (series.points || []).forEach((point) => rightPoints.push(point)));
  let leftScale = chartScale(leftPoints, model.id === "power" ? { zeroFloor: true } : {});
  let rightScale = rightPoints.length
    ? chartScale(rightPoints, model.id === "water" ? { zeroFloor: true } : {})
    : null;
  const alignedScales = alignChartScales(leftScale, rightScale);
  leftScale = alignedScales[0];
  rightScale = alignedScales[1];
  const x = (time) => margin.left + ((time - minTime) / (maxTime - minTime)) * plotW;
  const yLeft = (value) => margin.top + plotH - ((value - leftScale.min) / (leftScale.max - leftScale.min)) * plotH;
  const yRight = (value) => margin.top + plotH - ((value - rightScale.min) / (rightScale.max - rightScale.min)) * plotH;

  const primaryScale = leftScale || rightScale;
  const gridCount = primaryScale ? primaryScale.intervals : 3;
  for (let tick = 0; tick <= gridCount; tick += 1) {
    const ratio = tick / gridCount;
    const y = margin.top + plotH * ratio;
    svg.appendChild(svgNode("line", {
      x1: margin.left,
      y1: y,
      x2: width - margin.right,
      y2: y,
      class: "chart-grid"
    }));
    if (leftScale) {
      const value = leftScale.max - tick * leftScale.step;
      svg.appendChild(svgNode("text", {
        x: margin.left - 8,
        y: y + 3.5,
        "text-anchor": "end",
        class: "chart-tick"
      }, formatChartTick(value, leftScale.decimals)));
    }
    if (rightScale) {
      const value = rightScale.max - tick * rightScale.step;
      svg.appendChild(svgNode("text", {
        x: width - margin.right + 8,
        y: y + 3.5,
        "text-anchor": "start",
        class: "chart-tick"
      }, formatChartTick(value, rightScale.decimals)));
    }
  }

  svg.appendChild(svgNode("text", {
    x: margin.left,
    y: 13,
    "text-anchor": "start",
    class: "chart-axis-title"
  }, leftTitle));
  if (rightTitle) {
    svg.appendChild(svgNode("text", {
      x: width - margin.right,
      y: 13,
      "text-anchor": "end",
      class: "chart-axis-title"
    }, rightTitle));
  }

  svg.appendChild(svgNode("line", {
    x1: margin.left,
    y1: margin.top + plotH,
    x2: width - margin.right,
    y2: margin.top + plotH,
    class: "chart-axis"
  }));
  svg.appendChild(svgNode("line", {
    x1: margin.left,
    y1: margin.top,
    x2: margin.left,
    y2: margin.top + plotH,
    class: "chart-axis"
  }));
  if (dual) {
    svg.appendChild(svgNode("line", {
      x1: width - margin.right,
      y1: margin.top,
      x2: width - margin.right,
      y2: margin.top + plotH,
      class: "chart-axis"
    }));
  }

  for (let tick = 0; tick <= 3; tick += 1) {
    const ratio = tick / 3;
    const time = minTime + (maxTime - minTime) * ratio;
    svg.appendChild(svgNode("text", {
      x: x(time),
      y: height - 12,
      "text-anchor": tick === 0 ? "start" : tick === 3 ? "end" : "middle",
      class: "chart-tick"
    }, formatChartTime(time, days)));
  }

  const drawBars = (series, scale) => {
    const points = series.points || [];
    if (!points.length || !scale) return;
    const barWidth = Math.max(5, Math.min(30, plotW / Math.max(6, points.length * 1.8)));
    points.forEach((point) => {
      const value = Number(point.v);
      if (!Number.isFinite(value)) return;
      const y = yRight(value);
      const xCenter = x(point.t);
      const top = Math.min(y, margin.top + plotH);
      const bottom = margin.top + plotH;
      svg.appendChild(svgNode("rect", {
        x: xCenter - barWidth / 2,
        y: top,
        width: barWidth,
        height: Math.max(1, bottom - top),
        rx: 3,
        class: "chart-bar chart-bar-water"
      }));
    });
  };

  const drawLine = (series, scale, side) => {
    const points = (series.points || []).slice().sort((a, b) => a.t - b.t);
    if (!points.length || !scale) return;
    const yMap = side === "right" ? yRight : yLeft;
    const tone = webChartColors[series.id] || "chart-series-a";
    const coords = points.map((point) => {
      const value = Number(point.v);
      if (!Number.isFinite(value)) return null;
      return { x: x(point.t), y: yMap(value) };
    }).filter(Boolean);
    if (!coords.length) return;
    if (coords.length > 1) {
      let path = "M " + coords[0].x.toFixed(1) + " " + coords[0].y.toFixed(1);
      for (let index = 1; index < coords.length; index += 1) {
        path += " L " + coords[index].x.toFixed(1) + " " + coords[index].y.toFixed(1);
      }
      svg.appendChild(svgNode("path", {
        d: path,
        class: "chart-line " + tone,
        "data-series": series.id
      }));
    }
    if (coords.length <= 48) {
      coords.forEach((point) => {
        svg.appendChild(svgNode("circle", {
          cx: point.x.toFixed(1),
          cy: point.y.toFixed(1),
          r: 3,
          class: "chart-dot " + tone,
          "data-series": series.id
        }));
      });
    }
  };

  leftSeries.forEach((series) => {
    if (series.kind === "bar") drawBars(series, leftScale);
    else drawLine(series, leftScale, "left");
  });
  rightSeries.forEach((series) => {
    if (series.kind === "bar") drawBars(series, rightScale);
    else drawLine(series, rightScale, "right");
  });
  return svg;
};

const renderChart = (model) => {
  const card = make("figure", { className: "chart-card", dataset: { chart: model.id } });
  const head = make("figcaption", { className: "chart-head" }, [
    make("div", {}, [
      make("h4", { className: "chart-title", text: model.title }),
      make("p", { className: "muted small chart-subtitle", text: model.subtitle || "" })
    ])
  ]);
  card.appendChild(head);
  const legend = make("div", { className: "chart-legend" });
  const addLegend = (label, tone) => {
    legend.appendChild(make("span", { className: "chart-legend-item" }, [
      make("span", { className: "chart-swatch " + tone, "aria-hidden": "true" }),
      make("span", { text: label })
    ]));
  };
  if (model.id === "water") {
    if (model.level.points.length) addLegend(model.level.label, "chart-water");
    if (model.use.points.length) addLegend(model.use.label, "chart-water-bar");
  } else if (model.axes) {
    const tones = { battery_v: "chart-battery-v", battery_soc: "chart-soc" };
    model.series.forEach((series) => addLegend(series.label, tones[series.id] || "chart-series-a"));
  } else {
    model.series.forEach((series) => addLegend(series.label, webChartColors[series.id] || "chart-series-a"));
  }
  card.appendChild(legend);
  if (model.empty) {
    const empty = make("div", { className: "chart-empty" }, [
      make("img", {
        src: OFFGRID_WEB.scoutAssetUrl("pointing"),
        alt: "Scout",
        className: "chart-scout",
        width: "54",
        height: "54",
        decoding: "async"
      }),
      make("p", { className: "muted small", text: (model.emptyText || "No chart readings yet.") + " Scout will draw it when real samples arrive." })
    ]);
    card.appendChild(empty);
  } else {
    card.appendChild(make("div", { className: "chart-scroll" }, [buildChartSvg(model)]));
  }
  if (model.note) card.appendChild(make("p", { className: "muted small chart-note", text: model.note }));
  return card;
};

const renderReadingTiles = (container, readings) => {
  const grid = make("div", { className: "reading-grid" });
  (readings || []).forEach((reading) => {
    const item = reading && typeof reading === "object" ? reading : {};
    const available = Boolean(item.available && item.display && item.display !== "—");
    const tile = make("div", {
      className: "reading-tile" + (available ? "" : " reading-missing"),
      dataset: { reading: item.id || "" }
    }, [
      make("span", { className: "reading-label", text: item.label || item.id || "Reading" }),
      make("strong", { className: "reading-value", text: available ? String(item.display) : "—" }),
      make("span", { className: "muted small reading-note", text: available ? (item.note || (item.device ? item.device + " · " + item.point : "")) : "No reading" })
    ]);
    grid.appendChild(tile);
  });
  container.appendChild(grid);
};

const allIn = (root, selector) => (root && typeof root.querySelectorAll === "function" ? Array.from(root.querySelectorAll(selector)) : []);

const bindDynamicArmButtons = (rootNode) => {
  if (!rootNode) return;
  allIn(rootNode, "[data-house-armed]").forEach((button) => {
    if (button.dataset.armBound === "1") return;
    button.dataset.armBound = "1";
    button.addEventListener("click", () => {
      if (typeof setHouseArmed === "function") {
        setHouseArmed(button.dataset.houseArmed === "true");
      }
    });
  });
  const armed = Boolean(state.house && state.house.armed);
  const label = state.house ? (armed ? "Armed" : "Disarmed") : "Checking…";
  allIn(rootNode, "[data-armed-state]").forEach((item) => {
    item.textContent = label;
  });
  allIn(rootNode, "[data-house-armed]").forEach((button) => {
    const target = button.dataset.houseArmed === "true";
    const active = target === armed;
    button.classList.toggle("primary", active);
    button.classList.toggle("secondary", !active);
    button.setAttribute("aria-pressed", active ? "true" : "false");
    button.disabled = Boolean(state.houseBusy) || active;
  });
};

const armButtons = () => {
  const wrap = make("div", { className: "button-row wrap web-arm-buttons" });
  const arm = make("button", {
    type: "button",
    className: "button small primary",
    dataset: { houseArmed: "true" },
    "aria-label": "Arm the house",
    text: "Arm house"
  });
  const disarm = make("button", {
    type: "button",
    className: "button small secondary",
    dataset: { houseArmed: "false" },
    "aria-label": "Disarm the house",
    text: "Disarm house"
  });
  wrap.appendChild(arm);
  wrap.appendChild(disarm);
  return wrap;
};

const renderSecurityExtras = (container, detail) => {
  const box = make("div", { className: "node-extra security-extra" }, [
    make("p", { className: "armed-line" }, [
      make("span", { className: "muted small", text: "House state: " }),
      make("strong", { dataset: { armedState: "true" }, text: detail.armedLabel })
    ]),
    make("p", { className: "muted small", text: detail.summary || "Local checks only." }),
    armButtons()
  ]);
  const open = make("button", {
    type: "button",
    className: "button small secondary",
    text: "Open Security & Drones"
  });
  open.addEventListener("click", () => showView("security"));
  box.appendChild(open);
  container.appendChild(box);
};

const renderLearningExtras = (container, detail) => {
  const box = make("div", { className: "node-extra learning-extra" });
  const stats = make("div", { className: "learn-stats web-learn-stats" }, [
    make("div", { className: "stat-pill" }, [make("span", { className: "label", text: "Level" }), make("strong", { text: detail.levelTitle })]),
    make("div", { className: "stat-pill" }, [make("span", { className: "label", text: "XP" }), make("strong", { text: String(detail.xp) })]),
    make("div", { className: "stat-pill" }, [make("span", { className: "label", text: "Streak" }), make("strong", { text: detail.streakDays + " days" })]),
    make("div", { className: "stat-pill" }, [make("span", { className: "label", text: "Reviews due" }), make("strong", { text: String(detail.dueReviews) })])
  ]);
  box.appendChild(stats);
  if (detail.nextTopics.length) {
    const list = make("ul", { className: "plain-list web-next-topics" });
    detail.nextTopics.forEach((topic) => {
      list.appendChild(make("li", { text: topic.title + (topic.domain ? " · " + topic.domain : "") }));
    });
    box.appendChild(list);
  }
  const open = make("button", {
    type: "button",
    className: "button small secondary",
    text: "Open Learn"
  });
  open.addEventListener("click", () => showView("learn"));
  box.appendChild(open);
  container.appendChild(box);
};

const buildDetailContent = (container, id, details, charts) => {
  const detail = details[id];
  if (!detail) return;
  const head = make("div", { className: "node-detail-head" }, [
    make("div", {}, [
      make("p", { className: "eyebrow", text: "System · " + detail.label }),
      make("h3", { text: detail.label })
    ])
  ]);
  container.appendChild(head);
  if (detail.note) container.appendChild(make("p", { className: "muted small", text: detail.note }));
  if (id === "security") {
    renderSecurityExtras(container, detail);
    return;
  }
  if (id === "learning") {
    renderLearningExtras(container, detail);
    return;
  }
  renderReadingTiles(container, detail.readings);
  if (id === "warmth") {
    container.appendChild(make("p", { className: "muted small warmth-separate-note", text: "Temperature and propane are separate readings. No combined percentage is calculated." }));
  }
  (detail.chartIds || []).forEach((chartId) => {
    const model = charts[chartId];
    if (model) container.appendChild(renderChart(model));
  });
};

const renderHubDetail = (container, details) => {
  container.appendChild(make("div", { className: "node-detail-head" }, [
    make("div", {}, [
      make("p", { className: "eyebrow", text: "Home hub" }),
      make("h3", { text: "Home hub" })
    ])
  ]));
  container.appendChild(make("p", { className: "muted small", text: "Tap a system node to expand its details here. Full Dashboard shows all five at once." }));
  const summary = make("div", { className: "hub-summary-grid" });
  ["power", "water", "warmth"].forEach((id) => {
    const detail = details[id];
    if (!detail) return;
    summary.appendChild(make("div", { className: "hub-summary-tile", dataset: { system: id } }, [
      make("span", { className: "muted small", text: detail.label }),
      make("div", { className: "hub-summary-readings" }, (detail.readings || []).map((reading) =>
        make("span", { className: "chip" }, [
          make("span", { className: "muted small", text: (reading.label || "") + ": " }),
          make("strong", { text: reading.available ? String(reading.display) : "—" })
        ])
      ))
    ]));
  });
  container.appendChild(summary);
  container.appendChild(make("div", { className: "button-row wrap" }, [armButtons()]));
};

const renderNodeDetail = (details, charts) => {
  const box = byId("system-node-detail");
  const stage = byId("system-web-stage");
  if (!box || !stage) return;
  clearNode(box);
  const selected = state.webMode === "dashboard" ? "" : state.webSelected;
  allIn(stage, ".web-node").forEach((button) => {
    button.setAttribute("aria-expanded", button.dataset.system === selected ? "true" : "false");
    button.classList.toggle("is-selected", button.dataset.system === selected);
  });
  if (!selected) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  box.dataset.system = selected;
  const close = make("button", {
    type: "button",
    className: "button small secondary node-detail-close",
    text: "Close"
  });
  close.addEventListener("click", () => {
    state.webSelected = "";
    renderSystemWeb();
    const node = document.querySelector('.web-node[data-system="' + selected + '"]') || byId("web-hub");
    if (node && typeof node.focus === "function") node.focus();
  });
  const closeRow = make("div", { className: "node-detail-close-row" }, [close]);
  if (selected === "hub") {
    renderHubDetail(box, details);
  } else {
    buildDetailContent(box, selected, details, charts);
  }
  box.appendChild(closeRow);
  bindDynamicArmButtons(box);
  const heading = box.querySelector("h3");
  if (heading) heading.setAttribute("tabindex", "-1");
};

const renderFullDashboard = (details, charts, dashboard) => {
  const box = byId("system-full-dashboard");
  if (!box) return;
  clearNode(box);
  const banner = make("div", { className: "dashboard-banner" }, [
    make("img", {
      src: OFFGRID_WEB.scoutAssetUrl("idle"),
      alt: "Scout",
      className: "dashboard-scout",
      width: "64",
      height: "64",
      decoding: "async"
    }),
    make("div", {}, [
      make("p", { className: "eyebrow", text: "Scout's guide" }),
      make("p", { className: "dashboard-headline", text: OFFGRID_WEB.dashboardHeadline({ dashboard: dashboard }) })
    ])
  ]);
  box.appendChild(banner);
  const grid = make("div", { className: "dashboard-grid" });
  OFFGRID_WEB.SYSTEM_ORDER.forEach((id) => {
    const detail = details[id];
    if (!detail) return;
    const panel = make("section", {
      className: "dashboard-panel",
      dataset: { system: id }
    });
    const heading = make("div", { className: "node-detail-head" }, [
      make("div", {}, [
        make("p", { className: "eyebrow", text: "System · " + detail.label }),
        make("h3", { text: detail.label })
      ]),
      make("span", { className: "system-dot", "aria-hidden": "true" })
    ]);
    panel.appendChild(heading);
    const body = make("div", { className: "dashboard-panel-body" });
    if (id === "security") {
      renderSecurityExtras(body, detail);
    } else if (id === "learning") {
      renderLearningExtras(body, detail);
    } else {
      if (detail.note) body.appendChild(make("p", { className: "muted small", text: detail.note }));
      renderReadingTiles(body, detail.readings);
      if (id === "warmth") {
        body.appendChild(make("p", { className: "muted small warmth-separate-note", text: "Temperature and propane are separate readings. No combined percentage is calculated." }));
      }
      (detail.chartIds || []).forEach((chartId) => {
        const model = charts[chartId];
        if (model) body.appendChild(renderChart(model));
      });
    }
    panel.appendChild(body);
    bindDynamicArmButtons(panel);
    grid.appendChild(panel);
  });
  box.appendChild(grid);
};

const drawSpokes = () => {
  const stage = byId("system-web-stage");
  const svg = byId("system-web-spokes");
  if (!stage || !svg) return;
  clearNode(svg);
  if (typeof stage.getBoundingClientRect !== "function") return;
  const box = stage.getBoundingClientRect();
  if (!box || box.width < 2 || box.height < 2) return;
  svg.setAttribute("viewBox", "0 0 " + box.width.toFixed(1) + " " + box.height.toFixed(1));
  if (stage.dataset.layout !== "radial") {
    const railX = box.width / 2;
    svg.appendChild(svgNode("line", {
      x1: railX,
      y1: 98,
      x2: railX,
      y2: box.height - 58,
      class: "web-rail"
    }));
    return;
  }
  const hub = byId("web-hub");
  if (!hub) return;
  const hubBox = hub.getBoundingClientRect();
  const hubX = hubBox.left - box.left + hubBox.width / 2;
  const hubY = hubBox.top - box.top + hubBox.height / 2;
  allIn(stage, ".web-node").forEach((button) => {
    const id = button.dataset.system;
    const rect = button.getBoundingClientRect();
    const nodeX = rect.left - box.left + rect.width / 2;
    const nodeY = rect.top - box.top + rect.height / 2;
    const line = svgNode("line", {
      x1: hubX.toFixed(1),
      y1: hubY.toFixed(1),
      x2: nodeX.toFixed(1),
      y2: nodeY.toFixed(1),
      "data-system": id,
      class: "web-spoke" + (state.webSelected === id ? " active" : "")
    });
    svg.appendChild(line);
  });
};

const layoutSystemWeb = () => {
  const stage = byId("system-web-stage");
  if (!stage) return;
  let width = Number(stage.clientWidth) || 0;
  if (width < 2 && typeof stage.getBoundingClientRect === "function") {
    const rect = stage.getBoundingClientRect();
    width = rect ? Number(rect.width) || 0 : 0;
  }
  if (width < 2) return;
  const geometry = OFFGRID_WEB.webGeometry(width);
  stage.dataset.layout = geometry.mode;
  drawSpokes();
};

const renderInlineScout = () => {
  const card = byId("system-web-scout");
  if (!card) return;
  const img = byId("system-web-scout-image");
  const line = byId("system-web-scout-line");
  const dashboard = state.houseDashboard || {};
  let info;
  if (state.houseDashboardError) {
    info = OFFGRID_WEB.scoutFor({ error: state.houseDashboardError });
  } else if (state.houseDashboard && !dashboard.connected) {
    info = OFFGRID_WEB.scoutFor({
      empty: OFFGRID_WEB.clip(dashboard.message || "Connect Home Assistant in Studio to see real readings.", 150)
    });
  } else {
    const selected = state.webMode === "dashboard" ? "hub" : state.webSelected;
    const mood = WEB_MOODS[selected] || "pointing";
    const base = OFFGRID_WEB.scoutFor({ view: "control" });
    const lines = {
      power: "Solar, house load, battery volts and state of charge are live below.",
      water: "Tank level and the last 7 days of water use are live below.",
      warmth: "Temperature and propane stay separate. I never blend them into one number.",
      security: "Arm or disarm here. The phone companion shows the same state.",
      learning: "Your mission path is ready in Learn. Small steps add up.",
      hub: "This is your home web. Tap a node and I will open its details right here."
    };
    info = {
      key: "web-" + (selected || "hub"),
      mood,
      asset: OFFGRID_WEB.scoutAssetUrl(mood),
      line: lines[selected] || base.line,
      animated: true
    };
  }
  if (img && img.getAttribute("src") !== info.asset) img.setAttribute("src", info.asset);
  if (line && line.textContent !== info.line) line.textContent = info.line;
  card.dataset.mood = info.mood;
};

const renderNodeSummaries = () => {
  const summaries = OFFGRID_WEB.nodeSummaries({
    dashboard: state.houseDashboard,
    house: state.house,
    overview: state.overview
  });
  const set = (id, value) => {
    document.querySelectorAll('[data-node-summary="' + id + '"]').forEach((node) => {
      node.textContent = value === undefined || value === null ? "" : String(value);
    });
  };
  set("power", summaries.power.primary);
  set("water", summaries.water.primary);
  set("warmth", summaries.warmth.primary);
  set("warmth-propane", summaries.warmth.secondary);
  set("security", summaries.security.primary);
  set("learning", summaries.learning.primary);
  const hub = byId("web-hub-state");
  if (hub) {
    hub.textContent = summaries.connected
      ? (summaries.historyCount ? summaries.historyCount + " real samples" : "Connected · collecting")
      : "Local · no cloud";
  }
};

const renderSystemWeb = () => {
  if (!OFFGRID_WEB) return;
  const dashboardMode = state.webMode === "dashboard";
  const stage = byId("system-web-stage");
  const detail = byId("system-node-detail");
  const full = byId("system-full-dashboard");
  const inlineScout = byId("system-web-scout");
  const webBtn = byId("web-mode-web");
  const dashBtn = byId("web-mode-dashboard");
  const modeNote = byId("system-web-mode-note");
  if (stage) stage.hidden = dashboardMode;
  if (detail && dashboardMode) detail.hidden = true;
  if (full) full.hidden = !dashboardMode;
  if (inlineScout) inlineScout.hidden = dashboardMode;
  if (webBtn) {
    webBtn.classList.toggle("primary", !dashboardMode);
    webBtn.classList.toggle("secondary", dashboardMode);
    webBtn.setAttribute("aria-pressed", dashboardMode ? "false" : "true");
  }
  if (dashBtn) {
    dashBtn.classList.toggle("primary", dashboardMode);
    dashBtn.classList.toggle("secondary", !dashboardMode);
    dashBtn.setAttribute("aria-pressed", dashboardMode ? "true" : "false");
  }
  if (modeNote) {
    modeNote.textContent = dashboardMode
      ? "Everything expanded at once with real units and charts."
      : "Tap a system node to expand its details in place.";
  }
  renderNodeSummaries();
  const charts = OFFGRID_WEB.buildChartModels(state.houseDashboard || {});
  const details = OFFGRID_WEB.systemDetails({
    dashboard: state.houseDashboard,
    house: state.house,
    overview: state.overview
  });
  if (dashboardMode) {
    renderFullDashboard(details, charts, state.houseDashboard || {});
  } else {
    renderNodeDetail(details, charts);
  }
  renderInlineScout();
  layoutSystemWeb();
  if (typeof window.requestAnimationFrame === "function") {
    window.requestAnimationFrame(() => drawSpokes());
  } else {
    window.setTimeout(drawSpokes, 0);
  }
};

const toggleSystemNode = (id) => {
  const next = OFFGRID_WEB.selectSystem({ mode: state.webMode, selected: state.webSelected }, id);
  state.webMode = next.mode;
  state.webSelected = next.selected;
  renderSystemWeb();
  const detail = byId("system-node-detail");
  if (detail && !detail.hidden) {
    const heading = detail.querySelector("h3");
    if (heading && typeof heading.focus === "function") heading.focus({ preventScroll: false });
  }
};

const loadHouseDashboard = async () => {
  try {
    const data = await request("/api/house/dashboard");
    state.houseDashboard = data && typeof data === "object" ? data : null;
    state.houseDashboardError = "";
    if (data && data.house && typeof data.house === "object") {
      state.house = data.house;
      if (scoutGuideState.override && scoutGuideState.override.id === "house-dashboard-error") {
        if (scoutGuideState.timer) {
          window.clearTimeout(scoutGuideState.timer);
          scoutGuideState.timer = 0;
        }
        scoutGuideState.override = null;
      }
      if (typeof renderHouseState === "function") renderHouseState(state.house, { skipSystemWeb: true });
    }
  } catch (error) {
    state.houseDashboardError = friendlyApiError(error, "Home readings could not load.");
    notifyScout({ kind: "error", text: state.houseDashboardError, id: "house-dashboard-error" });
  }
  renderSystemWeb();
  checkScoutEmpty();
};

/* ---------------------------------------------------------------- */
/* Scout guide dock (present on every view and state)               */
/* ---------------------------------------------------------------- */

const scoutGuideState = { override: null, timer: 0, emptyText: "" };

const renderScoutDock = () => {
  const dock = byId("scout-guide");
  if (!dock || !OFFGRID_WEB) return;
  let input = { view: state.activeView || "home" };
  const override = scoutGuideState.override;
  if (override) {
    if (override.kind === "alert") input = { alert: override.text };
    else if (override.kind === "error") input = { error: override.text };
    else if (override.kind === "loading") input = { loading: true };
    else if (override.kind === "state") input = { state: override.state };
  } else if (scoutGuideState.emptyText) {
    input = { empty: "Scout sees an empty spot. " + scoutGuideState.emptyText };
  }
  const info = OFFGRID_WEB.scoutFor(input);
  const img = byId("scout-guide-image");
  const line = byId("scout-guide-line");
  if (img && img.getAttribute("src") !== info.asset) img.setAttribute("src", info.asset);
  if (line && line.textContent !== info.line) line.textContent = info.line;
  dock.dataset.mood = info.mood;
  dock.dataset.scoutKey = info.key;
  const onboardingDefault = "Scout will guide this one-time setup. You can change every limit later.";
  const lockDefault = "Scout stays local too. Your lock check happens only on this computer.";
  const onboardingError = override && override.kind === "error" && override.id === "onboarding-error";
  const lockError = override && override.kind === "error" && (override.id === "lock-error" || override.id === "lock-unlock-error" || override.id === "lock-form-error");
  setText("scout-onboarding-line", onboardingError ? info.line : onboardingDefault);
  setText("scout-lock-line", lockError ? info.line : lockDefault);
};

const notifyScout = (update) => {
  const data = update && typeof update === "object" ? update : {};
  if (scoutGuideState.timer) {
    window.clearTimeout(scoutGuideState.timer);
    scoutGuideState.timer = 0;
  }
  if (data.view) {
    scoutGuideState.override = null;
    scoutGuideState.emptyText = "";
    renderScoutDock();
    return;
  }
  if (data.loading) {
    scoutGuideState.override = { kind: "loading" };
    renderScoutDock();
    return;
  }
  if (data.state === "armed" || data.state === "disarmed") {
    scoutGuideState.override = { kind: "state", state: data.state };
    renderScoutDock();
    scoutGuideState.timer = window.setTimeout(() => {
      scoutGuideState.override = null;
      renderScoutDock();
    }, 9000);
    return;
  }
  const text = OFFGRID_WEB.clip(data.text || "", 160);
  if (!text) {
    renderScoutDock();
    return;
  }
  const kind = data.kind === "alert" || data.kind === "error" ? data.kind : "alert";
  scoutGuideState.override = { kind, text, id: data.id || "" };
  renderScoutDock();
  const hold = Number(data.holdMs) > 0 ? Number(data.holdMs) : 8000;
  scoutGuideState.timer = window.setTimeout(() => {
    scoutGuideState.override = null;
    renderScoutDock();
    checkScoutEmpty();
  }, hold);
};

const findVisibleEmptyText = () => {
  if (state.activeView === "control") {
    const dash = state.houseDashboard;
    if (dash && dash.connected === false) {
      return OFFGRID_WEB.clip(dash.message || "Connect Home Assistant in Studio on your computer.", 130);
    }
    return "";
  }
  const rootEl = byId("view-root");
  if (!rootEl) return "";
  const panel = rootEl.querySelector("[data-view-panel]:not([hidden])");
  if (!panel) return "";
  const candidates = allIn(panel, ".empty-note, .empty-state");
  for (let index = 0; index < candidates.length; index += 1) {
    const item = candidates[index];
    if (item.closest("[hidden]")) continue;
    if (item.getAttribute("aria-hidden") === "true") continue;
    const rect = item.getBoundingClientRect ? item.getBoundingClientRect() : { width: 1, height: 1 };
    if (rect.width < 2 || rect.height < 2) continue;
    const text = String(item.textContent || "").replace(/\s+/g, " ").trim();
    if (text) return OFFGRID_WEB.clip(text, 130);
  }
  return "";
};

const checkScoutEmpty = () => {
  if (!OFFGRID_WEB) return;
  const text = findVisibleEmptyText();
  if (text === scoutGuideState.emptyText) return;
  scoutGuideState.emptyText = text;
  renderScoutDock();
};

const setupScoutGuide = () => {
  if (!OFFGRID_WEB) return;
  renderScoutDock();
  if (typeof MutationObserver !== "undefined") {
    const rootEl = byId("view-root");
    if (rootEl) {
      let timer = 0;
      const observer = new MutationObserver(() => {
        if (timer) window.clearTimeout(timer);
        timer = window.setTimeout(() => {
          timer = 0;
          checkScoutEmpty();
        }, 180);
      });
      observer.observe(rootEl, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ["hidden", "class"]
      });
    }
  }
  window.setTimeout(checkScoutEmpty, 400);
};

const bindSystemWeb = () => {
  const webBtn = byId("web-mode-web");
  const dashBtn = byId("web-mode-dashboard");
  if (webBtn) {
    webBtn.addEventListener("click", () => {
      state.webMode = "web";
      state.webSelected = "";
      renderSystemWeb();
    });
  }
  if (dashBtn) {
    dashBtn.addEventListener("click", () => {
      state.webMode = "dashboard";
      state.webSelected = "";
      renderSystemWeb();
    });
  }
  document.querySelectorAll("#system-web-stage .web-node").forEach((button) => {
    button.addEventListener("click", () => toggleSystemNode(button.dataset.system));
  });
  const hub = byId("web-hub");
  if (hub) hub.addEventListener("click", () => toggleSystemNode("hub"));
  let resizeTimer = 0;
  const scheduleLayout = () => {
    if (resizeTimer) window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(() => {
      resizeTimer = 0;
      layoutSystemWeb();
    }, 80);
  };
  window.addEventListener("resize", () => {
    layoutSystemWeb();
    scheduleLayout();
  });
  const stage = byId("system-web-stage");
  if (stage && typeof ResizeObserver !== "undefined") {
    try {
      const observer = new ResizeObserver(scheduleLayout);
      observer.observe(stage);
    } catch (ignored) {
      /* Layout still updates on window resize when ResizeObserver is absent. */
    }
  }
  if (typeof window.OffGridScoutGuide === "object") {
    window.OffGridScoutGuide.setup();
  }
  renderSystemWeb();
  window.setTimeout(layoutSystemWeb, 0);
};

window.OffGridScoutGuide = {
  notify: notifyScout,
  render: renderScoutDock,
  refresh: renderScoutDock,
  setup: setupScoutGuide
};
