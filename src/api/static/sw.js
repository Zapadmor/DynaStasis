// Cache du shell statique uniquement ; /api/* n'est jamais mis en cache.
const CACHE = "seance-v15";
const SHELL = ["./", "index.html", "app.js?v=15", "manifest.json", "icon-192.png", "icon-512.png",
  ...["fonts/BilboSwashCaps-Regular.woff2", "fonts/IMFellEnglish-Regular.woff2", "fonts/EBGaramond-500.woff2", "fonts/Satoshi-Variable.woff2", "oeuvres/papier.jpg"].map((f) => "habillage/" + f)];
self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.startsWith("/api/")) return;
  e.respondWith(
    fetch(e.request).then((r) => {
      const copy = r.clone();
      caches.open(CACHE).then((c) => c.put(e.request, copy));
      return r;
    }).catch(() => caches.match(e.request))
  );
});
