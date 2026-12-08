import assert from "node:assert/strict";
import test from "node:test";
import { TELEMETRY_GROUP_KEYS } from "../js/model/core.js";
import {
  demoTelemetry,
  normalizeTelemetry,
  unavailableTelemetry,
} from "../js/telemetry.js";

const completeHealth = {
  simulated: false,
  adapter: "controller",
  lastReadAt: "2026-01-01T12:00:00.000Z",
  error: null,
  stale: false,
  groups: [...TELEMETRY_GROUP_KEYS],
  complete: true,
};

test("telemetry validation rejects malformed health payloads", () => {
  assert.equal(normalizeTelemetry(null), null);
  assert.equal(normalizeTelemetry([]), null);
  assert.equal(normalizeTelemetry({}), null);
  assert.equal(
    normalizeTelemetry({ ...completeHealth, lastReadAt: 12 }),
    null,
  );
  assert.equal(
    normalizeTelemetry({ ...completeHealth, groups: "power" }),
    null,
  );
  assert.equal(normalizeTelemetry({ ...completeHealth, complete: "yes" }), null);
});

test("telemetry completeness follows simulation and the full group list", () => {
  const simulated = normalizeTelemetry({
    ...completeHealth,
    simulated: true,
    adapter: "demo",
    lastReadAt: null,
    groups: [],
  });
  assert.equal(simulated.complete, true);

  const groupsMissing = normalizeTelemetry({ ...completeHealth, groups: [] });
  assert.equal(groupsMissing.complete, false);

  const groupsComplete = normalizeTelemetry(completeHealth);
  assert.equal(groupsComplete.complete, true);
  assert.equal(groupsComplete.available, true);

  const flagFalse = normalizeTelemetry({ ...completeHealth, complete: false });
  assert.equal(flagFalse.complete, false);
});

test("telemetry factories describe demo and unavailable states", () => {
  const demo = demoTelemetry();
  assert.equal(demo.available, true);
  assert.equal(demo.simulated, true);
  assert.equal(demo.complete, true);

  const unavailable = unavailableTelemetry();
  assert.equal(unavailable.available, false);
  assert.equal(unavailable.simulated, false);
  assert.equal(unavailable.adapter, "unknown");
  assert.equal(unavailable.stale, true);
  assert.equal(unavailable.complete, false);
  assert.deepEqual(unavailable.groups, []);
});
