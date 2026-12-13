import assert from "node:assert/strict";
import test from "node:test";
import {
  HISTORY_FIELDS,
  HISTORY_MAX_SAMPLES,
  HISTORY_RANGES,
  appendHistorySample,
  createHistoryPoint,
  historyResponse,
  normalizeHistorySamples,
} from "../js/history.js";
import { createInitialState, derive } from "../js/state.js";

const AT = Date.parse("2026-01-01T12:00:00.000Z");
const at = (secondsAgo) => new Date(AT - secondsAgo * 1000).toISOString();

function point(secondsAgo, overrides = {}) {
  return {
    at: at(secondsAgo),
    batteryPct: 50,
    solarW: 400,
    loadW: 300,
    freshPct: 60,
    greyPct: 20,
    blackPct: 10,
    cabinF: 68,
    bedroomF: 66,
    garageF: 58,
    outsideF: 55,
    batteryTempF: 75,
    ...overrides,
  };
}

test("a history point records the power, water and temperature readings", () => {
  const state = createInitialState(AT);
  const derived = derive(state);
  const sample = createHistoryPoint(state, derived, AT);
  assert.equal(sample.at, new Date(AT).toISOString());
  assert.equal(sample.batteryPct, 74);
  assert.equal(sample.solarW, Math.round(derived.solarW * 10) / 10);
  assert.equal(sample.loadW, Math.round(derived.loadW * 10) / 10);
  assert.equal(sample.freshPct, state.water.freshPct);
  assert.equal(sample.greyPct, state.water.greyPct);
  assert.equal(sample.blackPct, state.water.blackPct);
  assert.equal(sample.cabinF, 69);
  assert.equal(sample.bedroomF, state.climate.zones.bedroom.insideF);
  assert.equal(sample.garageF, state.climate.zones.garage.insideF);
  assert.equal(sample.outsideF, 57);
  assert.equal(sample.batteryTempF, 78);
  for (const key of HISTORY_FIELDS) {
    assert.equal(typeof sample[key], "number", key);
  }
});

test("normalization drops bad, future and expired samples and caps the set", () => {
  const samples = normalizeHistorySamples(
    {
      version: 1,
      samples: [
        point(60, { batteryPct: 41 }),
        point(60, { batteryPct: 42 }),
        { ...point(120), at: "not a time" },
        { ...point(180), loadW: "300" },
        point(8 * 24 * 3600),
        point(-120),
        point(30),
        point(15),
      ],
    },
    AT,
    { maxSamples: 3 },
  );
  assert.equal(samples.length, 3);
  assert.equal(samples[0].batteryPct, 42, "the last duplicate wins");
  assert.equal(samples.at(-1).at, at(15));
  assert.ok(
    samples.every((sample) => Date.parse(sample.at) <= AT + 60_000),
  );
  const capped = normalizeHistorySamples(samples, AT, { maxSamples: 2 });
  assert.equal(capped.length, 2);
  assert.equal(capped.at(-1).at, at(15));
});

test("append keeps seven days, replaces a duplicate and stays bounded", () => {
  let samples = appendHistorySample([], point(3600), { now: AT });
  samples = appendHistorySample(samples, point(0, { batteryPct: 80 }), {
    now: AT,
  });
  assert.equal(samples.length, 2);

  const replaced = appendHistorySample(
    samples,
    point(0, { batteryPct: 90 }),
    { now: AT },
  );
  assert.equal(replaced.length, 2);
  assert.equal(replaced.at(-1).batteryPct, 90);

  const expired = appendHistorySample(replaced, point(8 * 24 * 3600), {
    now: AT,
  });
  assert.equal(expired.length, 2);
  assert.ok(expired.every((sample) => Date.parse(sample.at) >= AT - HISTORY_RANGES["7d"].ms));

  const capped = appendHistorySample(expired, point(30), {
    now: AT,
    maxSamples: 2,
  });
  assert.equal(capped.length, 2);
  assert.ok(capped.length <= HISTORY_MAX_SAMPLES);
});

test("history responses filter the range and average one bucket", () => {
  const samples = [
    point(25 * 3600, { batteryPct: 10 }),
    point(30 * 60, { batteryPct: 40 }),
    point(25 * 60, { batteryPct: 60 }),
  ];

  const day = historyResponse(samples, "24h", AT);
  assert.equal(day.range, "24h");
  assert.equal(day.points.length, 1);
  assert.equal(day.points[0].batteryPct, 50);
  assert.equal(
    Date.parse(day.points[0].at),
    AT - 27.5 * 60 * 1000,
    "the point uses the mean sample time, not the bucket end",
  );
  assert.equal(Date.parse(day.from), AT - HISTORY_RANGES["24h"].ms);
  assert.equal(Date.parse(day.to), AT);

  const week = historyResponse(samples, "7d", AT);
  assert.equal(week.range, "7d");
  assert.equal(week.points.length, 2);
  assert.equal(week.points[0].batteryPct, 10);
  assert.equal(week.points[1].batteryPct, 50);

  assert.equal(historyResponse(samples, "30d", AT), null);
  const empty = historyResponse([], "24h", AT);
  assert.deepEqual(empty.points, []);
  assert.equal(empty.bucketMs, HISTORY_RANGES["24h"].ms / 144);
});

test("a dense history is downsampled to the chart point caps", () => {
  const samples = [];
  for (let index = 0; index < HISTORY_MAX_SAMPLES; index += 1) {
    samples.push(point((HISTORY_MAX_SAMPLES - 1 - index) * 60));
  }
  assert.equal(samples.length, 10_080);
  assert.equal(historyResponse(samples, "24h", AT).points.length, 144);
  assert.equal(historyResponse(samples, "7d", AT).points.length, 168);
});
