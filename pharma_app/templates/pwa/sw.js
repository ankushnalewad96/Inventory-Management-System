{% load static %}/* DukaanPro service worker (version {{ sw_version }}).
 * Caches only CSS, JS, fonts and icons. Pages with shop data always come
 * from the server; with no internet, the offline page is shown instead. */
const CACHE = "dukaanpro-v{{ sw_version }}";
const OFFLINE_URL = "{% url 'pwa_offline' %}";
const PRECACHE = [
  OFFLINE_URL,
  "{% static 'pwa/icon-192.png' %}",
  "{% static 'css/base.css' %}",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(PRECACHE)));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key)))
    ).then(() => self.clients.claim())
  );
});

function isAsset(url) {
  return (
    url.pathname.startsWith("{% get_static_prefix %}") ||
    url.hostname === "fonts.googleapis.com" ||
    url.hostname === "fonts.gstatic.com" ||
    url.hostname === "cdnjs.cloudflare.com" ||
    url.hostname === "cdn.jsdelivr.net"
  );
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;   // forms, saves: always straight to the server
  const url = new URL(request.url);

  // Pages: always fresh from the server; offline page if there is no internet.
  if (request.mode === "navigate") {
    event.respondWith(fetch(request).catch(() => caches.match(OFFLINE_URL)));
    return;
  }

  // CSS / JS / fonts / icons: from cache, refreshed in the background.
  if (isAsset(url)) {
    event.respondWith(
      caches.open(CACHE).then((cache) =>
        cache.match(request).then((cached) => {
          const network = fetch(request).then((response) => {
            if (response && (response.ok || response.type === "opaque")) cache.put(request, response.clone());
            return response;
          }).catch(() => cached);
          return cached || network;
        })
      )
    );
  }
});
