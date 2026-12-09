import assert from "node:assert/strict";
import test from "node:test";
import { createIdleLock } from "../js/app/idle.js";

function fakeTarget() {
  const listeners = new Map();
  return {
    addEventListener(type, listener) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(listener);
    },
    removeEventListener(type, listener) {
      listeners.get(type)?.delete(listener);
    },
    fire(type) {
      for (const listener of listeners.get(type) || []) listener();
    },
    count(type) {
      return listeners.get(type)?.size || 0;
    },
  };
}

function fakeTimers() {
  let nextId = 1;
  const timers = new Map();
  return {
    setTimer(callback, delay) {
      const id = nextId++;
      timers.set(id, { callback, delay });
      return id;
    },
    clearTimer(id) {
      timers.delete(id);
    },
    fire(id) {
      const timer = timers.get(id);
      timers.delete(id);
      timer.callback();
    },
    get size() {
      return timers.size;
    },
    get ids() {
      return [...timers.keys()];
    },
  };
}

test("idle lock resets on activity and calls onIdle at the timeout", () => {
  const target = fakeTarget();
  const timers = fakeTimers();
  let idle = 0;
  const lock = createIdleLock({
    timeoutMs: 1000,
    onIdle: () => {
      idle += 1;
    },
    target,
    setTimer: timers.setTimer,
    clearTimer: timers.clearTimer,
  });

  lock.start();
  assert.equal(timers.size, 1);
  const first = timers.ids[0];

  target.fire("keydown");
  assert.equal(timers.size, 1);
  const second = timers.ids[0];
  assert.notEqual(second, first);
  assert.equal(target.count("keydown"), 1);
  assert.equal(target.count("pointerdown"), 1);
  assert.equal(target.count("touchstart"), 1);
  assert.equal(target.count("wheel"), 1);

  timers.fire(second);
  assert.equal(idle, 1);
  assert.equal(timers.size, 0);
  assert.equal(target.count("keydown"), 0);
  assert.equal(lock.watching, false);
});

test("idle lock does not arm while inactive and stop removes listeners", () => {
  const target = fakeTarget();
  const timers = fakeTimers();
  let active = false;
  let idle = 0;
  const lock = createIdleLock({
    timeoutMs: 1000,
    onIdle: () => {
      idle += 1;
    },
    isActive: () => active,
    target,
    setTimer: timers.setTimer,
    clearTimer: timers.clearTimer,
  });

  lock.start();
  assert.equal(timers.size, 0);
  target.fire("pointerdown");
  assert.equal(timers.size, 0);

  active = true;
  lock.start();
  assert.equal(timers.size, 1);

  lock.stop();
  assert.equal(timers.size, 0);
  assert.equal(target.count("pointerdown"), 0);
  assert.equal(idle, 0);
});
