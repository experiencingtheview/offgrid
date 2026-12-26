// History panel: small SVG charts for the bounded local hub history.
import { $ } from "../dom.js";
import { HISTORY_RANGES } from "../history.js";
import { makeElement, setActiveGroup, setText } from "./helpers.js";

const COLORS = {
  battery: "#d8ef83",
  solar: "#f3b866",
  load: "#ff8275",
  fresh: "#91c9ff",
  grey: "#9bad9f",
  black: "#c59bff",
  outside: "#8bbdff",
  cabin: "#d8ef83",
  bedroom: "#f3b866",
  garage: "#c59bff",
  batteryTemp: "#ff9e94",
};

const WIDTH = 640;
const HEIGHT = 180;
const PAD = { left: 6, right: 6, top: 8, bottom: 8 };

const CHARTS = [
  {
    key: "battery",
    title: "Battery charge",
    unit: "%",
    fixed: { min: 0, max: 100 },
    series: [{ key: "batteryPct", label: "Battery", color: COLORS.battery }],
  },
  {
    key: "power",
    title: "Solar and load",
    unit: "W",
    series: [
      { key: "solarW", label: "Solar", color: COLORS.solar },
      { key: "loadW", label: "Load", color: COLORS.load },
    ],
  },
  {
    key: "tanks",
    title: "Tanks",
    unit: "%",
    fixed: { min: 0, max: 100 },
    series: [
      { key: "freshPct", label: "Fresh", color: COLORS.fresh },
      { key: "greyPct", label: "Grey", color: COLORS.grey },
      { key: "blackPct", label: "Black", color: COLORS.black },
    ],
  },
  {
    key: "temperature",
    title: "Temperatures",
    unit: "\u00b0F",
    series: [
      { key: "outsideF", label: "Outside", color: COLORS.outside },
      { key: "cabinF", label: "Living area", color: COLORS.cabin },
      { key: "bedroomF", label: "Bedroom", color: COLORS.bedroom },
      { key: "garageF", label: "Garage", color: COLORS.garage },
      { key: "batteryTempF", label: "Battery temp", color: COLORS.batteryTemp },
    ],
  },
];

const isNumber = (value) => typeof value === "number" && Number.isFinite(value);

function escapeXml(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function valuesFor(points, series) {
  const values = [];
  for (const point of points) {
    for (const item of series) {
      if (isNumber(point[item.key])) values.push(point[item.key]);
    }
  }
  return values;
}

function boundsFor(spec, points) {
  if (spec.fixed) return spec.fixed;
  const values = valuesFor(points, spec.series);
  if (spec.key === "power") {
    return { min: 0, max: Math.ceil(Math.max(1000, ...values) / 500) * 500 };
  }
  if (!values.length) return { min: 30, max: 90 };
  const min = Math.floor((Math.min(...values) - 5) / 10) * 10;
  const max = Math.ceil((Math.max(...values) + 5) / 10) * 10;
  if (max - min >= 20) return { min, max };
  const middle = (min + max) / 2;
  return {
    min: Math.floor((middle - 10) / 10) * 10,
    max: Math.ceil((middle + 10) / 10) * 10,
  };
}

function scaleLabel(spec, bounds) {
  const range = `${Math.round(bounds.min)}\u2013${Math.round(bounds.max)}`;
  return spec.unit === "%" ? `${range}%` : `${range} ${spec.unit}`;
}

function axisTime(iso, range) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return range === "7d"
    ? date.toLocaleDateString([], { month: "short", day: "numeric" })
    : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function chartSvg(spec, points, data, range, bounds) {
  const from = Date.parse(data.from);
  const to = Date.parse(data.to);
  const span = Number.isFinite(from) && Number.isFinite(to) && to > from
    ? to - from
    : 1;
  const plotWidth = WIDTH - PAD.left - PAD.right;
  const plotHeight = HEIGHT - PAD.top - PAD.bottom;
  const xFor = (at) => {
    const time = Date.parse(at);
    const ratio = Number.isFinite(time) ? (time - from) / span : 0;
    return PAD.left + Math.min(1, Math.max(0, ratio)) * plotWidth;
  };
  const yFor = (value) =>
    PAD.top +
    ((bounds.max - value) / Math.max(1, bounds.max - bounds.min)) * plotHeight;
  const bucketMs =
    Number.isFinite(data.bucketMs) && data.bucketMs > 0
      ? data.bucketMs
      : Math.max(60_000, span / 144);
  // A missing bucket means the series is discontinuous. Break the line instead
  // of drawing a straight segment across hours without samples.
  const gapMs = Math.max(bucketMs * 1.5, 60_000);

  const parts = [];
  for (const level of [0, 0.5, 1]) {
    const y = PAD.top + plotHeight * level;
    parts.push(
      `<line class="history-grid-line" x1="${PAD.left}" y1="${y}" x2="${WIDTH - PAD.right}" y2="${y}"></line>`,
    );
  }

  for (const series of spec.series) {
    const coordinates = points
      .filter(
        (point) =>
          isNumber(point[series.key]) && Number.isFinite(Date.parse(point.at)),
      )
      .map((point) => ({
        at: Date.parse(point.at),
        x: xFor(point.at),
        y: yFor(point[series.key]),
      }));
    const segments = [];
    let segment = [];
    for (const coordinate of coordinates) {
      if (segment.length && coordinate.at - segment.at(-1).at > gapMs) {
        segments.push(segment);
        segment = [];
      }
      segment.push(coordinate);
    }
    if (segment.length) segments.push(segment);
    for (const piece of segments) {
      if (piece.length === 1) {
        const [{ x, y }] = piece;
        parts.push(
          `<circle class="history-dot" cx="${x.toFixed(2)}" cy="${y.toFixed(2)}" r="3" fill="${series.color}"></circle>`,
        );
      } else {
        const path = piece
          .map(
            ({ x, y }, index) =>
              `${index === 0 ? "M" : "L"}${x.toFixed(2)} ${y.toFixed(2)}`,
          )
          .join(" ");
        parts.push(
          `<path class="history-line" d="${path}" fill="none" stroke="${series.color}" stroke-width="2" vector-effect="non-scaling-stroke"></path>`,
        );
      }
    }
  }

  const label = `${spec.title} for the ${HISTORY_RANGES[range]?.label || "selected range"}`;
  return `<svg class="history-chart" viewBox="0 0 ${WIDTH} ${HEIGHT}" role="img" aria-label="${escapeXml(label)}"><title>${escapeXml(label)}</title>${parts.join("")}</svg>`;
}

function statusText(history, transport) {
  const data = history?.data;
  const range = history?.range || "24h";
  const label = HISTORY_RANGES[range]?.label || "History";
  const points = Array.isArray(data?.points) ? data.points : [];
  if (history?.loading && !data) return "Loading history\u2026";
  if (!data) {
    if (history?.error) return history.error;
    if (transport !== "server") {
      return "History needs the hub server. Start it, then reload.";
    }
    return "No history yet. The hub records one sample each minute.";
  }
  if (!points.length) {
    return transport === "server"
      ? "No history yet. The hub records one sample each minute."
      : "History needs the hub server. Start it, then reload.";
  }
  const updated = history.fetchedAt
    ? new Date(history.fetchedAt).toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
      })
    : "";
  const parts = [
    label,
    `${points.length} point${points.length === 1 ? "" : "s"}`,
  ];
  if (updated) parts.push(`updated ${updated}`);
  if (history?.data?.simulated) parts.push("SIMULATED");
  if (transport !== "server") parts.push("hub server offline");
  if (history.loading) parts.push("updating\u2026");
  if (history.error) parts.push(history.error);
  return parts.join(" \u00b7 ");
}

function emptyText(history, transport) {
  if (history?.loading) return "Loading history\u2026";
  if (history?.error) return "History is unavailable.";
  if (transport !== "server") {
    return "Connect to the hub server to start a local history.";
  }
  return "No points yet. The first sample appears within a minute.";
}

export function renderHistory(history = null, { transport = "local" } = {}) {
  const range = history?.range || "24h";
  const panel = $("history-panel");
  if (panel) panel.dataset.range = range;
  setActiveGroup("[data-history-range]", "historyRange", range);
  setText("history-status", statusText(history, transport));

  const charts = $("history-charts");
  if (!charts) return;
  const data = history?.data;
  const points = Array.isArray(data?.points) ? data.points : [];
  const signature = data
    ? `${range}|${history.fetchedAt || 0}|${points.length}|${transport}`
    : `${range}|empty|${transport}|${history?.error || ""}`;
  if (charts.dataset.historySignature === signature) return;
  charts.dataset.historySignature = signature;
  charts.replaceChildren();

  if (!data || !points.length) {
    charts.append(makeElement("p", "history-empty", emptyText(history, transport)));
    return;
  }

  for (const spec of CHARTS) {
    const bounds = boundsFor(spec, points);
    const figure = makeElement("figure", "history-figure");
    const caption = makeElement("figcaption", "history-figure-head");
    caption.append(makeElement("strong", "", spec.title));
    caption.append(makeElement("span", "", scaleLabel(spec, bounds)));
    figure.append(caption);

    const legend = makeElement("div", "history-legend");
    for (const series of spec.series) {
      const item = makeElement("span", "history-legend-item");
      const chip = makeElement("i", "history-swatch");
      chip.setAttribute("aria-hidden", "true");
      chip.style.background = series.color;
      item.append(chip, makeElement("span", "", series.label));
      legend.append(item);
    }
    figure.append(legend);

    const host = makeElement("div", "history-chart-wrap");
    host.innerHTML = chartSvg(spec, points, data, range, bounds);
    figure.append(host);

    const axis = makeElement("div", "history-axis");
    axis.append(makeElement("span", "", axisTime(data.from, range)));
    axis.append(makeElement("span", "", "now"));
    figure.append(axis);

    charts.append(figure);
  }
}
