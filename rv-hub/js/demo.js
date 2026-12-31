// DEMO mode banner: shown only when the server reports demo: true.
(() => {
  const banner = document.getElementById("demo-banner");
  const badge = document.getElementById("sim-badge");
  fetch("/api/health", { cache: "no-store" })
    .then((response) => (response.ok ? response.json() : null))
    .then((health) => {
      if (!health || health.demo !== true) return;
      if (banner) {
        banner.hidden = false;
        banner.textContent =
          "DEMO MODE · fake RV and fake sensors · clearly simulated and isolated from real data";
      }
      if (badge) badge.textContent = "DEMO · SIMULATED";
    })
    .catch(() => {});
})();
