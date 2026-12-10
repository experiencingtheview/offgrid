/* OffGrid Studio: wall-phone mode with fullscreen and a screen wake lock. */
(() => {
  "use strict";

  const badge = document.getElementById("offgrid-badge");
  const actions = badge && badge.querySelector(".offgrid-actions");
  if (!badge || !actions) return;

  const logout = document.getElementById("offgrid-logout");
  const fullscreenSupported = Boolean(
    document.documentElement.requestFullscreen ||
      document.documentElement.webkitRequestFullscreen
  );

  const button = document.createElement("button");
  button.id = "offgrid-wall-toggle";
  button.type = "button";
  button.textContent = "Wall";
  button.title = "Wall mode: fullscreen and keep the screen awake";
  button.setAttribute("aria-label", "Wall mode");
  button.setAttribute("aria-pressed", "false");
  actions.insertBefore(button, logout || null);

  let active = false;
  let pending = false;
  let wakeLock = null;

  const isFullscreen = () =>
    document.fullscreenElement === document.documentElement ||
    document.webkitFullscreenElement === document.documentElement;

  const requestFullscreen = async () => {
    if (isFullscreen()) return true;
    if (document.documentElement.requestFullscreen) {
      await document.documentElement.requestFullscreen();
      return true;
    }
    if (document.documentElement.webkitRequestFullscreen) {
      document.documentElement.webkitRequestFullscreen();
      return true;
    }
    return false;
  };

  const exitFullscreen = async () => {
    if (!isFullscreen()) return;
    if (document.exitFullscreen) {
      await document.exitFullscreen();
      return;
    }
    if (document.webkitExitFullscreen) document.webkitExitFullscreen();
  };

  const holdScreen = async () => {
    if (!active || wakeLock || !navigator.wakeLock) return;
    try {
      const lock = await navigator.wakeLock.request("screen");
      if (!active) {
        try {
          await lock.release();
        } catch (error) {
          // The page left wall mode before the lock arrived.
        }
        return;
      }
      wakeLock = lock;
      lock.addEventListener("release", () => {
        if (wakeLock === lock) wakeLock = null;
      });
    } catch (error) {
      // A blocked wake lock must not break fullscreen wall mode.
    }
  };

  const releaseScreen = () => {
    if (!wakeLock) return;
    const lock = wakeLock;
    wakeLock = null;
    try {
      Promise.resolve(lock.release()).catch(() => {});
    } catch (error) {
      // The browser may already have released it.
    }
  };

  const setActive = (value) => {
    active = value;
    document.body.classList.toggle("offgrid-wall-mode", active);
    button.setAttribute("aria-pressed", active ? "true" : "false");
    button.textContent = active ? "Exit wall" : "Wall";
    button.title = active
      ? "Exit wall mode"
      : "Wall mode: fullscreen and keep the screen awake";
  };

  const enterWall = async () => {
    if (active || pending) return;
    pending = true;
    setActive(true);
    // Start both requests inside the click so the browser keeps user intent.
    const fullscreen = requestFullscreen().catch(() => false);
    const screen = holdScreen();
    await Promise.allSettled([fullscreen, screen]);
    pending = false;
  };

  const exitWall = async () => {
    if (!active) return;
    setActive(false);
    releaseScreen();
    try {
      await exitFullscreen();
    } catch (error) {
      // Leaving fullscreen can be refused when the page is already hidden.
    }
  };

  button.addEventListener("click", () => {
    if (active) exitWall();
    else enterWall();
  });

  const fullscreenChanged = () => {
    if (active && !pending && !isFullscreen()) exitWall();
  };
  document.addEventListener("fullscreenchange", fullscreenChanged);
  document.addEventListener("webkitfullscreenchange", fullscreenChanged);

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) releaseScreen();
    else if (active) holdScreen();
  });

  window.addEventListener("pagehide", () => {
    if (active) exitWall();
  });

  if (!fullscreenSupported) {
    button.title =
      "Wall mode keeps the screen awake; this browser does not offer fullscreen.";
  }
})();
