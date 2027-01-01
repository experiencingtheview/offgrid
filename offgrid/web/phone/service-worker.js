/* Optional offline shell for OffGrid Home. API responses are never cached. */
/* The phone server fills these placeholders from one source in phone.py. */
const CACHE = "__OFFGRID_FIELD_CACHE_NAME__";
const ASSET_VERSION = "__OFFGRID_FIELD_ASSET_VERSION__";
const ASSETS = [
  "/phone/",
  "/phone/phone.css",
  "/phone/phone.js",
  "/phone/i18n.js",
  "/phone/manifest.webmanifest",
  "/phone/field/",
  "/phone/field/field.html",
  "/phone/field/field.css",
  "/phone/field/field.js",
  "/phone/field/field-manifest.webmanifest",
  "/phone/companion/",
  "/phone/companion/companion.css",
  "/phone/companion/companion.js",
  "/phone/companion/companion-link.js",
  "/phone/companion/companion-manifest.webmanifest",
  "/phone/icon.svg",
  "/phone/icon-192.png",
  "/phone/icon-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(ASSETS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("message", (event) => {
  const port = event.ports && event.ports[0];
  if (port && event.data && event.data.type === "OFFGRID_FIELD_VERSION") {
    port.postMessage({ version: ASSET_VERSION, cache: CACHE, cacheVersion: ASSET_VERSION });
  }
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || !url.pathname.startsWith("/phone/")) return;
  if (
    url.pathname.startsWith("/phone/api/") ||
    url.pathname.startsWith("/phone/pair") ||
    url.pathname.startsWith("/phone/secure")
  ) return;

  event.respondWith(
    fetch(request)
      .then((response) => {
        if (response.ok && response.type === "basic") {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(request, copy)).catch(() => {});
        }
        return response;
      })
      .catch(() =>
        caches.match(request).then((hit) =>
          hit || caches.match(url.pathname.startsWith("/phone/field/") ? "/phone/field/" : url.pathname.startsWith("/phone/companion/") ? "/phone/companion/" : "/phone/")
        )
      )
  );
});
