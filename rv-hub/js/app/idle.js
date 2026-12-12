// Idle auto-lock: reset a timer on user activity while the lock is active.
export const IDLE_LOCK_MS = 5 * 60 * 1000;
const ACTIVITY_EVENTS = ["pointerdown", "keydown", "touchstart", "wheel"];

export function createIdleLock({
  timeoutMs = IDLE_LOCK_MS,
  onIdle,
  isActive = () => true,
  target = typeof document === "undefined" ? null : document,
  events = ACTIVITY_EVENTS,
  setTimer = (callback, delay) => setTimeout(callback, delay),
  clearTimer = (id) => clearTimeout(id),
} = {}) {
  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) {
    throw new RangeError("timeoutMs must be a positive number");
  }
  if (typeof onIdle !== "function") {
    throw new TypeError("onIdle must be a function");
  }

  let timer = null;
  let watching = false;

  const clear = () => {
    if (timer !== null) clearTimer(timer);
    timer = null;
  };
  const arm = () => {
    if (!watching || !isActive()) return;
    clear();
    timer = setTimer(() => {
      timer = null;
      watching = false;
      removeListeners();
      onIdle();
    }, timeoutMs);
  };
  const removeListeners = () => {
    if (!target) return;
    for (const event of events) target.removeEventListener(event, arm);
  };
  const addListeners = () => {
    if (!target) return;
    for (const event of events) {
      target.addEventListener(event, arm, { passive: true });
    }
  };

  return {
    start() {
      if (watching) {
        arm();
        return;
      }
      watching = true;
      addListeners();
      arm();
    },
    stop() {
      watching = false;
      clear();
      removeListeners();
    },
    touch: arm,
    get watching() {
      return watching;
    },
  };
}
