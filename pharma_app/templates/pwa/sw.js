{% load static %}/* DukaanPro service worker (version {{ sw_version }}).
 * Caches CSS, JS, fonts and icons, plus one page: New Sale, so bills can be
 * made with no internet (they are kept on the device and sent later, see
 * jss/offline_sales.js). Every other page comes from the server; with no
 * internet, the offline page is shown instead. */
const CACHE = "dukaanpro-v{{ sw_version }}";
// Not versioned: the saved New Sale page survives app updates. Cleared on logout.
const PAGE_CACHE = "dukaanpro-pages";
const OFFLINE_URL = "{% url 'pwa_offline' %}";
const SALE_URL = "{% url 'sale_create' %}";
const LOGOUT_URL = "{% url 'user_logout' %}";
const CATALOG_URL = "{% url 'javascript-catalog' %}";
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
      Promise.all(keys.filter((key) => key !== CACHE && key !== PAGE_CACHE).map((key) => caches.delete(key)))
    ).then(() => self.clients.claim())
  );
});

function isAsset(url) {
  return (
    url.pathname.startsWith("{% get_static_prefix %}") ||
    url.hostname === "fonts.googleapis.com" ||
    url.hostname === "fonts.gstatic.com" ||
    url.hostname === "cdnjs.cloudflare.com" ||
    url.hostname === "cdn.jsdelivr.net" ||
    url.hostname === "code.jquery.com"
  );
}

// New Sale: fresh from the server when online (and saved for later);
// the saved copy when there is no internet.
function salePage(request, url) {
  return fetch(request)
    .then((response) => {
      // Only the plain page is saved (not one filled from a quotation).
      if (response.ok && !response.redirected && !url.search) {
        const copy = response.clone();
        caches.open(PAGE_CACHE).then((cache) => cache.put(SALE_URL, copy));
      }
      return response;
    })
    .catch(() =>
      caches.open(PAGE_CACHE)
        .then((cache) => cache.match(SALE_URL))
        .then((saved) => saved || caches.match(OFFLINE_URL))
    );
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;   // forms, saves: always straight to the server
  const url = new URL(request.url);
  const sameSite = url.origin === self.location.origin;

  if (request.mode === "navigate") {
    if (sameSite && url.pathname === SALE_URL) {
      event.respondWith(salePage(request, url));
      return;
    }
    if (sameSite && url.pathname === LOGOUT_URL) {
      // The saved page has this shop's products and customers: forget it.
      event.respondWith(caches.delete(PAGE_CACHE).then(() => fetch(request)).catch(() => caches.match(OFFLINE_URL)));
      return;
    }
    // Other pages: always fresh from the server; offline page if there is no internet.
    event.respondWith(fetch(request).catch(() => caches.match(OFFLINE_URL)));
    return;
  }

  // Translations for page scripts: fresh when online (language may change), saved copy offline.
  if (sameSite && url.pathname === CATALOG_URL) {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response.ok) { const copy = response.clone(); caches.open(CACHE).then((cache) => cache.put(request, copy)); }
          return response;
        })
        .catch(() => caches.open(CACHE).then((cache) => cache.match(request)))
    );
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
