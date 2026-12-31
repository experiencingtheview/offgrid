import assert from "node:assert/strict";
import test from "node:test";
import { createInitialState, derive } from "../js/state.js";

const AT = Date.parse("2026-01-01T12:00:00.000Z");

test("every derived alert has a plain explanation with trigger, data, rule and change", () => {
  const state = createInitialState(AT);
  state.power.batteryPct = 15;
  state.water.freshPct = 10;
  state.propanePct = 8;
  const alerts = derive(state).alerts;
  assert.ok(alerts.length >= 3);
  for (const alert of alerts) {
    assert.ok(alert.explanation, `${alert.key} has no explanation`);
    for (const field of ["trigger", "data", "rule", "change"]) {
      assert.equal(typeof alert.explanation[field], "string", `${alert.key}.${field}`);
      assert.ok(alert.explanation[field].length > 0, `${alert.key}.${field} is empty`);
      assert.doesNotMatch(alert.explanation[field], /undefined/);
    }
    assert.ok(alert.explanation.trigger.includes(alert.detail));
  }
});

test("critical alerts include an emergency-services safety line", () => {
  const state = createInitialState(AT);
  state.safety.smoke = true;
  const alert = derive(state).alerts.find((item) => item.key === "smoke-alarm");
  assert.ok(alert);
  assert.equal(alert.severity, "critical");
  assert.match(alert.explanation.safety, /Call local emergency services/);
  assert.match(alert.explanation.change, /Do not disable this rule/);
});

test("load shedding alert explains the rule and how to change it", () => {
  const state = createInitialState(AT);
  state.power.batteryPct = 14;
  state.power.loadShedding = true;
  const alert = derive(state).alerts.find((item) => item.key === "load-shed");
  assert.ok(alert, "expected load-shed alert");
  assert.match(alert.explanation.rule, /keep life-safety loads/i);
  assert.match(alert.explanation.change, /shedForCapacity/);
});
