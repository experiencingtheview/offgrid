// Bounded local RV Hub history. This module is DOM-free and file-system-free
// so the server, browser and tests share the same sampling and bucketing rules.
// The server owns persistence in history.json; the browser only renders the API
// response. Raw samples are kept for seven days, then pruned on load and save.

export const HISTORY_SAMPLE_MS = 60_000;
export const HISTORY_RETENTION_MS = 7 * 24 * 60 * 60 * 1000;
export const HISTORY_MAX_SAMPLES = 10_080;
export const HISTORY_RANGES = Object.freeze({
  "24h": { label: "Last 24 hours", ms: 24 * 60 * 60 * 1000, points: 144 },
  "7d": { label: "Last 7 days", ms: 7 * 24 * 60 * 60 * 1000, points: 168 },
});
export const HISTORY_FIELDS = Object.freeze([
  "batteryPct",
  "solarW",
  "loadW",
  "freshPct",
  "greyPct",
  "blackPct",
  "cabinF",
  "bedroomF",
  "garageF",
  "outsideF",
  "batteryTempF",
]);

const FIELD_LIMITS = Object.freeze({
  batteryPct: [0, 100],
  solarW: [0, 10_000],
  loadW: [0, 20_000],
  freshPct: [0, 100],
  greyPct: [0, 100],
  blackPct: [0, 100],
  cabinF: [-60, 300],
  bedroomF: [-60, 300],
  garageF: [-60, 300],
  outsideF: [-60, 300],
  batteryTempF: [-60, 300],
});

const round = (value, places = 0) => {
  const factor = 10 ** places;
  return Math.round(value * factor) / factor;
};

const isObject = (value) =>
  value !== null && typeof value === "object" && !Array.isArray(value);

const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

function normalisePoint(value) {
  if (!isObject(value) || typeof value.at !== "string") return null;
  const at = Date.parse(value.at);
  if (!Number.isFinite(at)) return null;
  const point = {
    at: new Date(at).toISOString(),
    simulated: value.simulated === true,
  };
  for (const key of HISTORY_FIELDS) {
    if (typeof value[key] !== "number" || !Number.isFinite(value[key])) {
      return null;
    }
    const [min, max] = FIELD_LIMITS[key];
    point[key] = round(clamp(value[key], min, max), 1);
  }
  return point;
}

export function createHistoryPoint(state, derived, now = Date.now()) {
  const zones = state.climate.zones;
  return normalisePoint({
    at: new Date(now).toISOString(),
    simulated: state.simulated === true,
    batteryPct: state.power.batteryPct,
    solarW: Number.isFinite(derived?.solarW)
      ? derived.solarW
      : state.power.solarW,
    loadW: Number.isFinite(derived?.loadW) ? derived.loadW : 0,
    freshPct: state.water.freshPct,
    greyPct: state.water.greyPct,
    blackPct: state.water.blackPct,
    cabinF: zones.cabin.insideF,
    bedroomF: zones.bedroom.insideF,
    garageF: zones.garage.insideF,
    outsideF: state.climate.outsideF,
    batteryTempF: state.power.batteryTempF,
  });
}

export function normalizeHistorySamples(
  raw,
  now = Date.now(),
  {
    retentionMs = HISTORY_RETENTION_MS,
    maxSamples = HISTORY_MAX_SAMPLES,
  } = {},
) {
  const source = Array.isArray(raw)
    ? raw
    : isObject(raw) && Array.isArray(raw.samples)
      ? raw.samples
      : [];
  const newest = now + 60_000;
  const oldest = now - retentionMs;
  const byTime = new Map();
  for (const value of source) {
    const point = normalisePoint(value);
    if (!point) continue;
    const at = Date.parse(point.at);
    if (at < oldest || at > newest) continue;
    byTime.set(point.at, point);
  }
  return [...byTime.values()]
    .sort((left, right) => Date.parse(left.at) - Date.parse(right.at))
    .slice(-maxSamples);
}

export function appendHistorySample(
  samples,
  point,
  {
    now = Date.now(),
    retentionMs = HISTORY_RETENTION_MS,
    maxSamples = HISTORY_MAX_SAMPLES,
  } = {},
) {
  const nextPoint = normalisePoint(point);
  if (!nextPoint) return samples;
  const next = samples.filter((item) => item.at !== nextPoint.at);
  next.push(nextPoint);
  next.sort((left, right) => Date.parse(left.at) - Date.parse(right.at));
  const oldest = now - retentionMs;
  return next
    .filter((item) => Date.parse(item.at) >= oldest)
    .slice(-maxSamples);
}

function averageBucket(bucket, fields, from, to) {
  const times = bucket
    .map((item) => Date.parse(item.at))
    .filter((at) => Number.isFinite(at));
  const mean = times.length
    ? Math.round(times.reduce((sum, at) => sum + at, 0) / times.length)
    : from;
  const point = { at: new Date(clamp(mean, from, to)).toISOString() };
  for (const key of fields) {
    const sum = bucket.reduce((total, item) => total + item[key], 0);
    point[key] = round(sum / bucket.length, 1);
  }
  return point;
}

export function historyResponse(
  samples,
  rangeKey,
  now = Date.now(),
  { sampleMs = HISTORY_SAMPLE_MS, simulated = false } = {},
) {
  const range = HISTORY_RANGES[rangeKey];
  if (!range) return null;
  const from = now - range.ms;
  const to = now;
  const bucketMs = range.ms / range.points;
  const buckets = new Map();
  for (const sample of samples) {
    const at = Date.parse(sample.at);
    if (!Number.isFinite(at) || at < from || at > to) continue;
    const index = Math.min(
      range.points - 1,
      Math.max(0, Math.floor((at - from) / bucketMs)),
    );
    if (!buckets.has(index)) buckets.set(index, []);
    buckets.get(index).push(sample);
  }
  const points = [...buckets.entries()]
    .sort(([left], [right]) => left - right)
    .map(([, bucket]) => averageBucket(bucket, HISTORY_FIELDS, from, to));
  return {
    range: rangeKey,
    simulated: Boolean(simulated),
    from: new Date(from).toISOString(),
    to: new Date(to).toISOString(),
    sampleMs:
      Number.isFinite(sampleMs) && sampleMs > 0 ? sampleMs : HISTORY_SAMPLE_MS,
    bucketMs,
    points,
  };
}
