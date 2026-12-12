/* Urban Health Collect (technicians and riders): keeps the app itself opening with no signal (19 Dec 2026).

   What is kept on the phone: the app's own page, the map module, fonts and icons, and the map tiles of the areas
   already looked at today (a small, capped set). What is never kept here: anything under /api/. The day's route
   itself is saved by the page (localStorage, cleared at sign-out and the next day) so it can say how old it is. */
const SHELL = "uh-collect-shell-v1", TILES = "uh-collect-tiles-v1", MAX_TILES = 240;
const ASSETS = ["/tech", "/umap.js?v=1", "/tech/manifest.webmanifest", "/brand/svg/user-icon.svg", "/brand/doodle.svg",
                "/a/inter.3100e775.woff2", "/a/intertight.77fefe8c.woff2", "/a/manrope.a30ddcd3.woff2"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => Promise.all(ASSETS.map((u) => c.add(new Request(u, { credentials: "same-origin" })).catch(() => null)))).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k.startsWith("uh-collect-") && k !== SHELL && k !== TILES).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

async function trimTiles() {
  const c = await caches.open(TILES), ks = await c.keys();
  for (let i = 0; i < ks.length - MAX_TILES; i++) await c.delete(ks[i]);
}

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin === location.origin) {
    if (url.pathname.startsWith("/api/")) return;                      // live data: always the network, never a copy
    if (req.mode === "navigate" && (url.pathname === "/tech" || url.pathname === "/tech/")) {
      // the newest app when there is signal, the last one when there is not
      e.respondWith(fetch(req).then((r) => { if (r.ok) { const cp = r.clone(); caches.open(SHELL).then((c) => c.put("/tech", cp)); } return r; })
        .catch(() => caches.match("/tech").then((r) => r || new Response("<h1>No signal</h1><p>Open Collect again when you have signal.</p>", { headers: { "content-type": "text/html" } }))));
      return;
    }
    if (ASSETS.includes(url.pathname + url.search) || ASSETS.includes(url.pathname)) {
      e.respondWith(caches.match(req, { ignoreSearch: false }).then((hit) => {
        const net = fetch(req).then((r) => { if (r.ok) { const cp = r.clone(); caches.open(SHELL).then((c) => c.put(req, cp)); } return r; });
        return hit || net;
      }));
    }
    return;
  }
  if (/(^|\.)tile\.openstreetmap\.org$/.test(url.hostname)) {
    // tiles already seen stay readable for the day's route; new ones come from the network as usual
    e.respondWith(caches.open(TILES).then((c) => c.match(req).then((hit) => hit || fetch(req).then((r) => { if (r.ok || r.type === "opaque") { c.put(req, r.clone()); trimTiles(); } return r; }))));
  }
});
