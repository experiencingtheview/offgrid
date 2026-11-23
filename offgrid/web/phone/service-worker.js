/* Optional offline shell for OffGrid Home. API responses are never cached. */
const CACHE = "offgrid-phone-v1";
const ASSETS = [
  "/phone/",
  "/phone/phone.css",
  "/phone/phone.js",
  "/phone/manifest.webmanifest",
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
      .catch(() => caches.match(request).then((hit) => hit || caches.match("/phone/")))
  );
});
