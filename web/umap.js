/* UMap — one map module for every Urban Health screen (family app, partner portal, technician app, admin, public pages).

   Google Maps (Maps JavaScript API only, loaded once, lazily, the first time a screen actually draws a map) when
   /api/v1/config says maps.provider is "google"; otherwise — no key, the key refused, or Google unreachable — a small
   OpenStreetMap tile engine with the same pins, lines and camera. Both engines look the same: a light, muted base map,
   Urban Health blue (#2F5BFF) accents and bold custom pins.

   UMap.map(el, opts)            → Promise<M>  a map in el (see M below)
   UMap.track(el, opts)          → Promise<T>  live technician / rider tracking: route line, moving marker, ETA
   UMap.list(el, items, opts)    → Promise<L>  nearby list + map: the selected card's pin grows, a tapped pin selects its card
   UMap.route(from, to)          → Promise<{path, km, min, src}>  road route from our server (straight curve when Google Routes is off)
   UMap.pin(kind, opts)          → SVG string of a brand pin (home, lab, pharmacy, hospital, clinic, blood, tech, rider, sos, me, stop…)
   UMap.dirUrl(p) / UMap.viewUrl(p) → Google Maps directions / place links (open the phone's maps app)
   UMap.google()                 → Promise<google.maps | false>
   <div data-umap='{"c":[lat,lng],"p":[[lat,lng,"lab","label"]]}'>…static fallback…</div>
                                 → upgraded in place, by itself, wherever it appears (server pages and HTML strings)

   M: view(c,z,anim) fit(points,pad,maxZoom) pin(id,p,opt) pins(list) unpin(id) select(id) line(id,path,opt) unline(id)
      circle(id,c,metres,opt) center() zoom() on(ev,fn) resize() destroy()      ev: idle, dragstart, click, select

   Privacy: this file sends nothing anywhere except tile/map requests for the area on screen and, for routes, the two
   points to our own server. No analytics, no tracking. */
(function () {
  "use strict";
  if (window.UMap) return;
  const BLUE = "#2F5BFF", INK = "#0B1220";
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (v) => (v == null || v === "" || isNaN(+v) ? null : +v);
  const P = (p) => { if (!p) return null; if (Array.isArray(p)) p = { lat: p[0], lng: p[1] }; const a = num(p.lat), b = num(p.lng); return a == null || b == null || (a === 0 && b === 0) ? null : { lat: a, lng: b }; };
  const km = (a, b) => { a = P(a); b = P(b); if (!a || !b) return null; const r = Math.PI / 180, dl = (b.lat - a.lat) * r, dg = (b.lng - a.lng) * r, x = Math.sin(dl / 2) ** 2 + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(dg / 2) ** 2; return 12742 * Math.asin(Math.sqrt(x)); };
  const ease = (t) => (t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2);

  /* ---------- brand base map: light, muted roads, quiet POIs ---------- */
  const STYLE = [
    { elementType: "geometry", stylers: [{ color: "#F3F5F9" }] },
    { elementType: "labels.icon", stylers: [{ visibility: "off" }] },
    { elementType: "labels.text.fill", stylers: [{ color: "#6B7385" }] },
    { elementType: "labels.text.stroke", stylers: [{ color: "#FFFFFF" }, { weight: 3 }] },
    { featureType: "administrative.land_parcel", stylers: [{ visibility: "off" }] },
    { featureType: "administrative.neighborhood", elementType: "labels.text.fill", stylers: [{ color: "#8A92A3" }] },
    { featureType: "poi", elementType: "geometry", stylers: [{ color: "#ECEFF4" }] },
    { featureType: "poi", elementType: "labels", stylers: [{ visibility: "off" }] },
    { featureType: "poi.park", elementType: "geometry", stylers: [{ color: "#E2F0E5" }] },
    { featureType: "poi.medical", elementType: "geometry", stylers: [{ color: "#FBEAEB" }] },
    { featureType: "road", elementType: "geometry", stylers: [{ color: "#FFFFFF" }] },
    { featureType: "road", elementType: "geometry.stroke", stylers: [{ color: "#E3E7EE" }] },
    { featureType: "road", elementType: "labels.text.fill", stylers: [{ color: "#8A92A3" }] },
    { featureType: "road.highway", elementType: "geometry", stylers: [{ color: "#FFFFFF" }] },
    { featureType: "road.highway", elementType: "geometry.stroke", stylers: [{ color: "#D5DBE6" }] },
    { featureType: "transit", stylers: [{ visibility: "off" }] },
    { featureType: "water", elementType: "geometry", stylers: [{ color: "#D4E2F6" }] },
    { featureType: "water", elementType: "labels.text.fill", stylers: [{ color: "#7C93B8" }] },
  ];
  // the address picker keeps shop and building names: they are how people find their own door
  const STYLE_PICK = STYLE.filter((s) => !(s.featureType === "poi" && s.elementType === "labels") && s.elementType !== "labels.icon")
    .concat([{ featureType: "poi", elementType: "labels.text.fill", stylers: [{ color: "#7A8394" }] }, { featureType: "poi", elementType: "labels.icon", stylers: [{ saturation: -80 }, { lightness: 25 }] }]);

  /* ---------- pins ---------- */
  const G = {
    home: '<path d="M4 11.5l8-7 8 7V20a1 1 0 0 1-1 1h-4.5v-6h-5v6H5a1 1 0 0 1-1-1z"/>',
    lab: '<path d="M9 3h6M10 3v6l-5 9.2A2 2 0 0 0 6.8 21h10.4a2 2 0 0 0 1.8-2.8L14 9V3"/><path d="M7.5 15h9"/>',
    pharmacy: '<rect x="3.5" y="8.5" width="17" height="7" rx="3.5" transform="rotate(-45 12 12)"/><path d="M9.5 9.5l5 5"/>',
    hospital: '<path d="M12 6.5v11M6.5 12h11" stroke-width="3.2"/>',
    clinic: '<path d="M6 3.5v5a4 4 0 0 0 8 0v-5"/><path d="M10 12.5v2.5a4.5 4.5 0 0 0 9 0v-2"/><circle cx="19" cy="11" r="1.8"/>',
    blood: '<path d="M12 3.5s-6 6.8-6 11a6 6 0 0 0 12 0c0-4.2-6-11-6-11z" fill="#fff" stroke="none"/>',
    tech: '<path d="M3 7h11v9H3zM14 10h4l3 3v3h-7"/><circle cx="7" cy="17.5" r="1.8"/><circle cx="17" cy="17.5" r="1.8"/>',
    rider: '<circle cx="5.5" cy="17" r="3"/><circle cx="18.5" cy="17" r="3"/><path d="M5.5 17h6l3-6h-4M14.5 11l4 6M15 7h2.5"/>',
    store: '<path d="M4 9.5l1.2-5h13.6l1.2 5M4 9.5V20h16V9.5M4 9.5h16M9.5 20v-5.5h5V20"/>',
    sos: '<path d="M12 7v6.5M12 16.6v.4" stroke-width="3"/>',
    camp: '<path d="M12 3.5s-6 6.8-6 11a6 6 0 0 0 12 0c0-4.2-6-11-6-11z" fill="#fff" stroke="none"/>',
    place: '<circle cx="12" cy="12" r="3.6" fill="#fff" stroke="none"/>',
    csc: '<path d="M4 20h16M6 20V10M18 20V10M12 20V10M3 10l9-6 9 6z"/>',
  };
  const KIND = {
    home: ["#2F5BFF", "home"], work: ["#2F5BFF", "home"], lab: ["#0E9488", "lab"], pharmacy: ["#16A34A", "pharmacy"], hospital: ["#E5484D", "hospital"],
    clinic: ["#F08C00", "clinic"], doctor: ["#F08C00", "clinic"], blood: ["#D92D20", "blood"], bloodbank: ["#D92D20", "blood"], camp: ["#D92D20", "camp"],
    donor: ["#D92D20", "blood"], tech: [BLUE, "tech"], rider: [BLUE, "rider"], store: [INK, "store"], shop: [INK, "store"], sos: ["#E11D48", "sos"],
    place: [BLUE, "place"], csc: ["#5B6474", "csc"], other: ["#5B6474", "place"],
  };
  const ROUND = { tech: 1, rider: 1, me: 1, sos: 1, stop: 1, dot: 1 };
  function pinSvg(kind, o) {
    o = o || {}; kind = kind || "place";
    const k = KIND[kind] || KIND.other, col = o.color || k[0], g = G[o.glyph || k[1]] || G.place, sel = !!o.sel, dim = !!o.dim;
    let w, h, ax, ay, body;
    if (kind === "me" || kind === "dot") {
      const c = o.color || (kind === "me" ? BLUE : INK); w = h = 34; ax = ay = 17;
      body = `<circle cx="17" cy="17" r="15" fill="${c}" fill-opacity=".16"/><circle cx="17" cy="17" r="7.5" fill="${c}" stroke="#fff" stroke-width="3"/>`;
    } else if (kind === "sos") {
      w = h = 46; ax = ay = 23;
      body = `<circle cx="23" cy="23" r="21" fill="${col}" fill-opacity=".18"/><circle cx="23" cy="23" r="13" fill="${col}" stroke="#fff" stroke-width="3"/><g transform="translate(14.6 14.6) scale(.7)" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">${g}</g>`;
    } else if (kind === "stop") {
      w = h = 32; ax = ay = 16; const c = o.color || (o.first ? BLUE : "#7A8394");
      body = `<circle cx="16" cy="16" r="13.5" fill="${c}" stroke="#fff" stroke-width="3"/><text x="16" y="20.5" text-anchor="middle" font-size="13" font-weight="700" fill="#fff" font-family="Inter,system-ui,sans-serif">${esc(o.n == null ? "" : o.n)}</text>`;
    } else if (ROUND[kind]) {
      w = h = 50; ax = ay = 25;
      body = `<circle cx="25" cy="25" r="23" fill="${col}" fill-opacity=".18"/><circle cx="25" cy="25" r="17" fill="${col}" stroke="#fff" stroke-width="3"/><g transform="translate(15.4 15.4) scale(.8)" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">${g}</g>`;
    } else {
      w = 40; h = 52; ax = 20; ay = 50;
      body = `<ellipse cx="20" cy="49.5" rx="6.5" ry="2.3" fill="#0B1220" fill-opacity=".22"/><path d="M20 47.5S5 32.4 5 20.2a15 15 0 1 1 30 0C35 32.4 20 47.5 20 47.5z" fill="${col}" stroke="#fff" stroke-width="2.6"/><g transform="translate(11 11.2) scale(.75)" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">${g}</g>`;
    }
    let lw = 0, lh = 0;
    if (o.label) {   // a pill above the pin: "12 min", "You", "H · 2.1 km"
      const t = String(o.label).slice(0, 28); lw = Math.round(t.length * 6.9 + 20); lh = 26;
      const W = Math.max(w, lw), dx = (W - w) / 2, lx = (W - lw) / 2;
      body = `<g transform="translate(${lx} 0)"><rect x="1" y="1" width="${lw - 2}" height="${lh - 4}" rx="11" fill="#fff" stroke="#E3E7EE"/><text x="${lw / 2}" y="16.5" text-anchor="middle" font-size="12.5" font-weight="700" fill="${INK}" font-family="Inter,system-ui,sans-serif">${esc(t)}</text></g><g transform="translate(${dx} ${lh})">${body}</g>`;
      ax += dx; ay += lh; w = W; h += lh;
    }
    const s = sel ? 1.22 : 1;
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${Math.round(w * s)}" height="${Math.round(h * s)}" viewBox="0 0 ${w} ${h}"${dim ? ' opacity=".55"' : ""}>${body}</svg>`;
    return { svg, w: Math.round(w * s), h: Math.round(h * s), ax: Math.round(ax * s), ay: Math.round(ay * s) };
  }

  /* ---------- config and the Google loader (one script tag per page, ever) ---------- */
  let CFG = null, GP = null, GOK = null;
  const badKey = () => { try { return Date.now() - (+localStorage.getItem("uh-gm-bad") || 0) < 864e5; } catch (_) { return false; } };
  async function config() {
    if (CFG) return CFG;
    try { const r = await fetch("/api/v1/config", { credentials: "same-origin", headers: { "x-tht": "1" } }); CFG = ((await r.json()) || {}).maps || {}; } catch (_) { CFG = {}; }
    return CFG;
  }
  const LIVE = new Set();   // every Google map on the page, so a refused key can move them all to OpenStreetMap
  const prevAuth = window.gm_authFailure;
  window.gm_authFailure = function () {
    GOK = false; GP = Promise.resolve(false);
    try { localStorage.setItem("uh-gm-bad", String(Date.now())); } catch (_) {}
    LIVE.forEach((w) => { try { w._fallback(); } catch (_) {} });
    if (typeof prevAuth === "function") try { prevAuth(); } catch (_) {}
  };
  function google() {
    if (GP) return GP;
    GP = (async () => {
      const W0 = window.google;   // (this function is itself called google: always say window.google here)
      if (W0 && W0.maps && W0.maps.importLibrary && GOK !== false) return libs();
      if (badKey()) return false;
      const c = await config();
      if (c.provider !== "google" || !c.key) return false;
      const ok = await new Promise((res) => {
        window.__umapcb = () => res(true);
        const s = document.createElement("script");
        s.src = "https://maps.googleapis.com/maps/api/js?key=" + encodeURIComponent(c.key) + "&loading=async&callback=__umapcb&v=weekly&region=IN&language=en";
        s.async = true; s.onerror = () => res(false); document.head.appendChild(s);
        setTimeout(() => res(false), 10000);
      });
      if (!ok || !(window.google && window.google.maps)) return false;
      return libs();
    })().catch(() => false);
    return GP;
  }
  async function libs() {
    const g = window.google.maps;
    if (g.importLibrary) { await g.importLibrary("maps"); await g.importLibrary("core"); await g.importLibrary("marker"); }
    GOK = GOK === false ? false : true;
    return GOK ? g : false;
  }

  /* ---------- engine 1: Google ---------- */
  function GEngine(host, o, emit, g) {
    const adv = !!(o.mapId && g.marker && g.marker.AdvancedMarkerElement);
    const map = new g.Map(host, Object.assign({
      center: o.center, zoom: o.zoom, disableDefaultUI: true, zoomControl: !!o.controls, clickableIcons: false, keyboardShortcuts: false,
      gestureHandling: o.interactive === false ? "none" : (o.gesture || "greedy"), backgroundColor: "#F3F5F9",
      isFractionalZoomEnabled: false,
    }, adv ? { mapId: o.mapId } : { styles: o.style === "pick" ? STYLE_PICK : STYLE }));
    const PN = {}, LN = {}, CI = {};
    map.addListener("idle", () => emit("idle"));
    map.addListener("dragstart", () => emit("dragstart"));
    map.addListener("click", (e) => emit("click", e && e.latLng ? { lat: e.latLng.lat(), lng: e.latLng.lng() } : null));
    const icon = (k, opt) => { const s = pinSvg(k, opt); return { url: "data:image/svg+xml;charset=UTF-8," + encodeURIComponent(s.svg), scaledSize: new g.Size(s.w, s.h), anchor: new g.Point(s.ax, s.ay) }; };
    const node = (k, opt) => { const s = pinSvg(k, opt), d = document.createElement("div"); d.innerHTML = s.svg; d.style.cssText = `width:${s.w}px;height:${s.h}px;transform:translate(${s.w / 2 - s.ax}px,${s.h - s.ay}px);line-height:0`; return d; };
    const pos = (m) => { const p = adv ? m.position : m.getPosition(); return p ? (typeof p.lat === "function" ? { lat: p.lat(), lng: p.lng() } : { lat: p.lat, lng: p.lng }) : null; };
    const place = (m, p) => adv ? (m.position = p) : m.setPosition(p);
    return {
      kind: "google", map,
      center() { const c = map.getCenter(); return c ? { lat: c.lat(), lng: c.lng() } : o.center; },
      zoom() { return map.getZoom(); },
      view(c, z, anim) { if (z != null && z !== map.getZoom()) map.setZoom(z); anim === false ? map.setCenter(c) : map.panTo(c); },
      fit(pts, pad, maxZ) {
        const b = new g.LatLngBounds(); pts.forEach((p) => b.extend(p));
        if (pts.length === 1) { map.panTo(pts[0]); if (map.getZoom() < (maxZ || 16)) map.setZoom(maxZ || 16); return; }
        map.fitBounds(b, pad);
        if (maxZ) g.event.addListenerOnce(map, "idle", () => { if (map.getZoom() > maxZ) map.setZoom(maxZ); });
      },
      inView(p) { const b = map.getBounds(); return !b || b.contains(p); },
      setPin(id, p, opt, anim) {
        let m = PN[id];
        const k = opt.kind || "place", key = JSON.stringify([k, opt.label || "", !!opt.sel, !!opt.dim, opt.n == null ? "" : opt.n, opt.color || "", opt.first || ""]);
        if (!m) {
          m = adv ? new g.marker.AdvancedMarkerElement({ map, position: p, content: node(k, opt), title: opt.title || "", zIndex: opt.z || 1, gmpClickable: !!opt.onClick })
            : new g.Marker({ map, position: p, icon: icon(k, opt), title: opt.title || "", zIndex: opt.z || 1, optimized: false, clickable: !!opt.onClick });
          m.__k = key; PN[id] = m;
          if (opt.onClick) m.addListener("click", () => opt.onClick(id));
          return;
        }
        if (m.__k !== key) { m.__k = key; adv ? (m.content = node(k, opt)) : m.setIcon(icon(k, opt)); }
        adv ? (m.zIndex = (opt.z || 1) + (opt.sel ? 100 : 0)) : m.setZIndex((opt.z || 1) + (opt.sel ? 100 : 0));
        const a = pos(m);
        if (!anim || !a || (a.lat === p.lat && a.lng === p.lng)) { place(m, p); return; }
        const t0 = performance.now(); cancelAnimationFrame(m.__raf);
        const step = (t) => { const f = ease(Math.min(1, (t - t0) / anim)); place(m, { lat: a.lat + (p.lat - a.lat) * f, lng: a.lng + (p.lng - a.lng) * f }); if (f < 1) m.__raf = requestAnimationFrame(step); };
        m.__raf = requestAnimationFrame(step);
      },
      delPin(id) { const m = PN[id]; if (!m) return; adv ? (m.map = null) : m.setMap(null); delete PN[id]; },
      setLine(id, path, opt) {
        const L = LN[id] || (LN[id] = {
          under: opt.dash ? null : new g.Polyline({ map, strokeColor: "#fff", strokeOpacity: 1, strokeWeight: (opt.width || 5) + 4, zIndex: 1, clickable: false }),
          top: new g.Polyline({ map, clickable: false, zIndex: 2, strokeColor: opt.color || BLUE, strokeOpacity: opt.dash ? 0 : 0.95, strokeWeight: opt.width || 5,
            icons: opt.dash ? [{ icon: { path: "M 0,-1 0,1", strokeOpacity: 0.9, strokeColor: opt.color || "#7A8394", scale: 3 }, offset: "0", repeat: "12px" }] : [] }),
        });
        L.under && L.under.setPath(path); L.top.setPath(path);
      },
      delLine(id) { const L = LN[id]; if (!L) return; L.under && L.under.setMap(null); L.top.setMap(null); delete LN[id]; },
      setCircle(id, c, m, opt) {
        const C = CI[id] || (CI[id] = new g.Circle({ map, clickable: false, strokeColor: opt.color || BLUE, strokeOpacity: 0.6, strokeWeight: 1.5, fillColor: opt.color || BLUE, fillOpacity: opt.fill == null ? 0.08 : opt.fill }));
        C.setCenter(c); C.setRadius(m);
      },
      delCircle(id) { const C = CI[id]; if (C) { C.setMap(null); delete CI[id]; } },
      resize() {}, destroy() { Object.keys(PN).forEach((k) => this.delPin(k)); Object.keys(LN).forEach((k) => this.delLine(k)); Object.keys(CI).forEach((k) => this.delCircle(k)); g.event.clearInstanceListeners(map); host.innerHTML = ""; },
    };
  }

  /* ---------- engine 2: OpenStreetMap tiles, drawn by hand (no key, no library) ---------- */
  const T = 256;
  const wx = (lng, z) => (lng + 180) / 360 * T * 2 ** z;
  const wy = (lat, z) => { const r = Math.max(-85, Math.min(85, lat)) * Math.PI / 180; return (1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2 * T * 2 ** z; };
  const ll = (x, y, z) => { const s = T * 2 ** z, n = Math.PI - 2 * Math.PI * y / s; return { lat: 180 / Math.PI * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n))), lng: x / s * 360 - 180 }; };
  function OEngine(host, o, emit) {
    let Z = Math.round(o.zoom || 15), cx = wx(o.center.lng, Z), cy = wy(o.center.lat, Z), tw = null, idleT = null;
    const MINZ = 3, MAXZ = 19, PN = {}, LN = {}, CI = {};
    host.classList.add("um-osm");
    host.innerHTML = `<div class="um-t"></div><svg class="um-v" xmlns="http://www.w3.org/2000/svg"></svg><div class="um-m"></div><a class="um-a" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap</a>${o.controls ? '<div class="um-z"><button type="button" data-z="1" aria-label="Zoom in">+</button><button type="button" data-z="-1" aria-label="Zoom out">−</button></div>' : ""}`;
    const tl = host.querySelector(".um-t"), sv = host.querySelector(".um-v"), ml = host.querySelector(".um-m"), imgs = new Map();
    const W = () => host.clientWidth || 320, H = () => host.clientHeight || 220;
    const sx = (p) => wx(p.lng, Z) - (cx - W() / 2), sy = (p) => wy(p.lat, Z) - (cy - H() / 2);
    function draw() {
      const w = W(), h = H(), x0 = cx - w / 2, y0 = cy - h / 2, n = 2 ** Z, seen = new Set();
      for (let tx = Math.floor(x0 / T); tx * T < x0 + w; tx++) for (let ty = Math.floor(y0 / T); ty * T < y0 + h; ty++) {
        if (ty < 0 || ty >= n) continue;
        const k = `${Z}/${((tx % n) + n) % n}/${ty}`; seen.add(k + "@" + tx);
        let im = imgs.get(k + "@" + tx);
        if (!im) { im = document.createElement("img"); im.alt = ""; im.draggable = false; im.decoding = "async"; im.src = `https://tile.openstreetmap.org/${k}.png`; tl.appendChild(im); imgs.set(k + "@" + tx, im); }
        im.style.transform = `translate(${Math.round(tx * T - x0)}px,${Math.round(ty * T - y0)}px)`;
      }
      imgs.forEach((im, k) => { if (!seen.has(k)) { im.remove(); imgs.delete(k); } });
      for (const id in PN) { const m = PN[id]; m.el.style.transform = `translate(${Math.round(sx(m.p) - m.ax)}px,${Math.round(sy(m.p) - m.ay)}px)`; }
      sv.setAttribute("width", w); sv.setAttribute("height", h); sv.setAttribute("viewBox", `0 0 ${w} ${h}`);
      let s = "";
      for (const id in CI) { const c = CI[id], r = c.m / (156543.03392 * Math.cos(c.c.lat * Math.PI / 180) / n); s += `<circle cx="${sx(c.c).toFixed(1)}" cy="${sy(c.c).toFixed(1)}" r="${r.toFixed(1)}" fill="${c.o.color || BLUE}" fill-opacity="${c.o.fill == null ? 0.08 : c.o.fill}" stroke="${c.o.color || BLUE}" stroke-opacity=".6" stroke-width="1.5"/>`; }
      for (const id in LN) {
        const L = LN[id], pts = L.path.map((p) => sx(p).toFixed(1) + "," + sy(p).toFixed(1)).join(" ");
        if (!L.o.dash) s += `<polyline points="${pts}" fill="none" stroke="#fff" stroke-width="${(L.o.width || 5) + 4}" stroke-linecap="round" stroke-linejoin="round"/>`;
        s += `<polyline points="${pts}" fill="none" stroke="${L.o.color || (L.o.dash ? "#7A8394" : BLUE)}" stroke-width="${L.o.dash ? 3 : L.o.width || 5}" stroke-linecap="round" stroke-linejoin="round"${L.o.dash ? ' stroke-dasharray="2 8"' : ""}/>`;
      }
      sv.innerHTML = s;
    }
    const idle = () => { clearTimeout(idleT); idleT = setTimeout(() => emit("idle"), 220); };
    function glide(tx, ty, ms) {
      cancelAnimationFrame(tw); const ax = cx, ay = cy, t0 = performance.now();
      if (!ms || Math.hypot(tx - ax, ty - ay) > 3 * Math.max(W(), H())) { cx = tx; cy = ty; draw(); idle(); return; }
      const step = (t) => { const f = ease(Math.min(1, (t - t0) / ms)); cx = ax + (tx - ax) * f; cy = ay + (ty - ay) * f; draw(); if (f < 1) tw = requestAnimationFrame(step); else idle(); };
      tw = requestAnimationFrame(step);
    }
    function zoomTo(z, at) {
      z = Math.max(MINZ, Math.min(MAXZ, z)); if (z === Z) return;
      const c = at || ll(cx, cy, Z); const keep = at ? [at.x, at.y] : null;
      Z = z; cx = wx(c.lng, Z); cy = wy(c.lat, Z);
      if (keep) { cx += W() / 2 - keep[0]; cy += H() / 2 - keep[1]; }
      imgs.forEach((im) => im.remove()); imgs.clear(); draw(); idle();
    }
    if (o.interactive !== false) {
      let drag = null, moved = 0;
      const coop = o.gesture === "cooperative";   // a map inside a page that scrolls: one finger and the wheel scroll the page
      host.style.touchAction = coop ? "pan-y pinch-zoom" : "none"; host.style.cursor = "grab";
      host.addEventListener("pointerdown", (e) => { if (e.target.closest(".um-z,.um-a,.um-pin[data-c]") || (coop && e.pointerType === "touch")) return; cancelAnimationFrame(tw); drag = [e.clientX, e.clientY]; moved = 0; try { host.setPointerCapture(e.pointerId); } catch (_) {} });
      host.addEventListener("pointermove", (e) => { if (!drag) return; const dx = e.clientX - drag[0], dy = e.clientY - drag[1]; if (!moved && Math.hypot(dx, dy) > 3) { moved = 1; emit("dragstart"); } cx -= dx; cy -= dy; drag = [e.clientX, e.clientY]; draw(); });
      const up = (e) => { if (!drag) return; drag = null; if (moved) idle(); else { const r = host.getBoundingClientRect(); emit("click", ll(cx - W() / 2 + e.clientX - r.left, cy - H() / 2 + e.clientY - r.top, Z)); } };
      host.addEventListener("pointerup", up); host.addEventListener("pointercancel", () => { drag = null; });
      let wt = 0;
      host.addEventListener("wheel", (e) => { if (coop && !e.ctrlKey && !e.metaKey) return; e.preventDefault(); if (Date.now() - wt < 250) return; wt = Date.now(); const r = host.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, p = ll(cx - W() / 2 + x, cy - H() / 2 + y, Z); zoomTo(Z + (e.deltaY < 0 ? 1 : -1), Object.assign(p, { x, y })); }, { passive: false });
      host.addEventListener("dblclick", (e) => { const r = host.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, p = ll(cx - W() / 2 + x, cy - H() / 2 + y, Z); zoomTo(Z + 1, Object.assign(p, { x, y })); });
      host.querySelectorAll("[data-z]").forEach((b) => { b.onclick = (e) => { e.stopPropagation(); zoomTo(Z + +b.dataset.z); }; });
    }
    let ro = null; try { ro = new ResizeObserver(() => draw()); ro.observe(host); } catch (_) {}
    draw(); setTimeout(() => emit("idle"), 30);
    return {
      kind: "osm",
      center() { return ll(cx, cy, Z); }, zoom() { return Z; },
      view(c, z, anim) { if (z != null && z !== Z) { Z = Math.max(MINZ, Math.min(MAXZ, Math.round(z))); imgs.forEach((im) => im.remove()); imgs.clear(); cx = wx(c.lng, Z); cy = wy(c.lat, Z); draw(); idle(); return; } glide(wx(c.lng, Z), wy(c.lat, Z), anim === false ? 0 : 450); },
      fit(pts, pad, maxZ) {
        if (!pts.length) return; pad = pad == null ? 48 : pad; maxZ = maxZ || 17;
        let z = maxZ; const w = W() - 2 * pad, h = H() - 2 * pad;
        for (; z > MINZ; z--) { const xs = pts.map((p) => wx(p.lng, z)), ys = pts.map((p) => wy(p.lat, z)); if (Math.max(...xs) - Math.min(...xs) <= w && Math.max(...ys) - Math.min(...ys) <= h) break; }
        const xs = pts.map((p) => wx(p.lng, z)), ys = pts.map((p) => wy(p.lat, z)), tx = (Math.max(...xs) + Math.min(...xs)) / 2, ty = (Math.max(...ys) + Math.min(...ys)) / 2;
        if (z !== Z) { Z = z; imgs.forEach((im) => im.remove()); imgs.clear(); cx = tx; cy = ty; draw(); idle(); } else glide(tx, ty, 450);
      },
      inView(p) { const x = sx(p), y = sy(p); return x > 20 && y > 30 && x < W() - 20 && y < H() - 10; },
      setPin(id, p, opt, anim) {
        const s = pinSvg(opt.kind || "place", opt); let m = PN[id];
        if (!m) {
          const el = document.createElement("div"); el.className = "um-pin"; if (opt.onClick) { el.dataset.c = 1; el.onclick = (e) => { e.stopPropagation(); opt.onClick(id); }; }
          if (opt.title) el.title = opt.title; ml.appendChild(el); m = PN[id] = { el, p, key: "" };
        }
        const key = s.svg; if (m.key !== key) { m.key = key; m.el.innerHTML = s.svg; m.ax = s.ax; m.ay = s.ay; }
        m.el.style.zIndex = (opt.z || 1) + (opt.sel ? 100 : 0);
        const a = m.p; cancelAnimationFrame(m.raf);
        if (!anim || !a || (a.lat === p.lat && a.lng === p.lng)) { m.p = p; draw(); return; }
        const t0 = performance.now();
        const step = (t) => { const f = ease(Math.min(1, (t - t0) / anim)); m.p = { lat: a.lat + (p.lat - a.lat) * f, lng: a.lng + (p.lng - a.lng) * f }; m.el.style.transform = `translate(${Math.round(sx(m.p) - m.ax)}px,${Math.round(sy(m.p) - m.ay)}px)`; if (f < 1) m.raf = requestAnimationFrame(step); };
        m.raf = requestAnimationFrame(step);
      },
      delPin(id) { const m = PN[id]; if (m) { m.el.remove(); delete PN[id]; } },
      setLine(id, path, opt) { LN[id] = { path, o: opt }; draw(); }, delLine(id) { delete LN[id]; draw(); },
      setCircle(id, c, m, opt) { CI[id] = { c, m, o: opt }; draw(); }, delCircle(id) { delete CI[id]; draw(); },
      resize() { draw(); }, destroy() { try { ro && ro.disconnect(); } catch (_) {} host.innerHTML = ""; host.classList.remove("um-osm"); },
    };
  }

  /* ---------- the map object every screen gets (keeps its own state, so it can move engines) ---------- */
  const CSS = `.um-host{position:absolute;inset:0;overflow:hidden;background:#F3F5F9;font:13px/1.3 Inter,system-ui,sans-serif}
.um-osm .um-t img{position:absolute;left:0;top:0;width:256px;height:256px;max-width:none;user-select:none;pointer-events:none;filter:saturate(.35) brightness(1.05) contrast(.92)}
.um-osm .um-v{position:absolute;left:0;top:0;pointer-events:none}.um-osm .um-m{position:absolute;left:0;top:0}
.um-pin{position:absolute;left:0;top:0;line-height:0;will-change:transform}.um-pin[data-c]{cursor:pointer}
.um-a{position:absolute;right:6px;bottom:4px;font-size:10px;color:#5B6474;background:rgba(255,255,255,.8);padding:1px 5px;border-radius:4px;text-decoration:none;z-index:3}
.um-z{position:absolute;right:12px;bottom:28px;display:flex;flex-direction:column;background:#fff;border-radius:12px;box-shadow:0 2px 10px rgba(11,18,32,.16);overflow:hidden;z-index:3}
.um-z button{width:40px;height:40px;border:0;background:#fff;font-size:20px;color:#0B1220;cursor:pointer}.um-z button+button{border-top:1px solid #EEF0F4}
.um-loc{position:absolute;right:12px;top:12px;width:42px;height:42px;border-radius:21px;border:0;background:#fff;box-shadow:0 2px 12px rgba(11,18,32,.18);display:grid;place-items:center;cursor:pointer;z-index:4;color:${BLUE}}
.um-on .um-static{display:none}
.um-sel{outline:2.5px solid ${BLUE}!important;outline-offset:-2.5px;box-shadow:0 6px 20px rgba(47,91,255,.18)!important}`;
  function css() { if (document.getElementById("umap-css")) return; const s = document.createElement("style"); s.id = "umap-css"; s.textContent = CSS; document.head.appendChild(s); }

  async function map(el, o) {
    o = Object.assign({ zoom: 15, interactive: true, pad: 48, gesture: "cooperative" }, o || {});   // inside a scrolling page by default; full-screen maps pass "greedy"
    css();
    const cfg = await config();
    const c0 = P(o.center) || (o.fit && o.fit.map(P).find(Boolean)) || { lat: 13.0827, lng: 80.2707 };
    const host = document.createElement("div"); host.className = "um-host";
    if (getComputedStyle(el).position === "static") el.style.position = "relative";
    const S = { pins: {}, lines: {}, circles: {}, sel: null }, H = {};
    const emit = (ev, d) => (H[ev] || []).forEach((f) => { try { f(d); } catch (_) {} });
    let E = null;
    const g = o.noGoogle ? false : await google();
    const W = {
      el, host, get engine() { return E.kind; }, get gmap() { return E.map || null; },
      on(ev, fn) { (H[ev] = H[ev] || []).push(fn); return W; },
      center() { return E.center(); }, zoom() { return E.zoom(); },
      view(c, z, anim) { c = P(c); if (c) E.view(c, z, anim); return W; },
      fit(pts, pad, maxZ) { const ps = (pts || []).map(P).filter(Boolean); if (ps.length) E.fit(ps, pad == null ? o.pad : pad, maxZ || o.maxZoom || 17); return W; },
      fitAll(pad, maxZ) { const ps = Object.values(S.pins).filter((x) => !x.opt.nofit).map((x) => x.p); Object.values(S.lines).forEach((l) => ps.push(...l.path)); return W.fit(ps, pad, maxZ); },
      inView(p) { p = P(p); return !p || E.inView(p); },
      pin(id, p, opt) { p = P(p); if (!p) { W.unpin(id); return W; } opt = Object.assign({}, opt || {}); if (S.sel === id) opt.sel = true; const anim = opt.anim; delete opt.anim; S.pins[id] = { p, opt }; E.setPin(id, p, opt, anim); return W; },
      pins(list, keep) {   // replace a set of pins: [{id, lat, lng, kind, label, title, onClick}]
        const ids = new Set();
        (list || []).forEach((x, i) => { const id = String(x.id != null ? x.id : "p" + i); ids.add(id); W.pin(id, x, x); });
        Object.keys(S.pins).forEach((id) => { if (!ids.has(id) && !(keep && keep(id))) W.unpin(id); });
        return W;
      },
      unpin(id) { delete S.pins[id]; E.delPin(id); return W; },
      select(id) {
        const was = S.sel; S.sel = id == null ? null : String(id);
        [was, S.sel].forEach((k) => { if (k != null && S.pins[k]) { const x = S.pins[k]; x.opt = Object.assign({}, x.opt, { sel: k === S.sel }); E.setPin(k, x.p, x.opt); } });
        if (S.sel && S.pins[S.sel] && !E.inView(S.pins[S.sel].p)) E.view(S.pins[S.sel].p);
        emit("select", S.sel); return W;
      },
      line(id, path, opt) { const ps = (path || []).map(P).filter(Boolean); if (ps.length < 2) { W.unline(id); return W; } S.lines[id] = { path: ps, opt: opt || {} }; E.setLine(id, ps, opt || {}); return W; },
      unline(id) { delete S.lines[id]; E.delLine(id); return W; },
      circle(id, c, m, opt) { c = P(c); if (!c || !m) { W.uncircle(id); return W; } S.circles[id] = { c, m, opt: opt || {} }; E.setCircle(id, c, m, opt || {}); return W; },
      uncircle(id) { delete S.circles[id]; E.delCircle(id); return W; },
      resize() { E.resize(); return W; },
      destroy() { LIVE.delete(W); E.destroy(); host.remove(); },
      _fallback() {   // the key was refused: same pins, lines and view on OpenStreetMap
        if (E.kind !== "google") return;
        const c = E.center(), z = E.zoom(); LIVE.delete(W); E.destroy();
        E = OEngine(host, Object.assign({}, o, { center: c, zoom: z }), emit); replay();
        if (Object.keys(S.pins).length) W.fitAll(); else E.view(c, Math.min(z || 15, 17), false);
      },
    };
    function replay() {
      for (const id in S.circles) { const x = S.circles[id]; E.setCircle(id, x.c, x.m, x.opt); }
      for (const id in S.lines) { const x = S.lines[id]; E.setLine(id, x.path, x.opt); }
      for (const id in S.pins) { const x = S.pins[id]; E.setPin(id, x.p, x.opt); }
    }
    el.appendChild(host);
    try { E = g ? GEngine(host, Object.assign({}, o, { center: c0, mapId: cfg.mapId || "" }), emit, g) : OEngine(host, Object.assign({}, o, { center: c0 }), emit); }
    catch (_) { E = OEngine(host, Object.assign({}, o, { center: c0 }), emit); }
    if (E.kind === "google") LIVE.add(W);
    if (o.locate) {   // "use my current location"
      const b = document.createElement("button"); b.type = "button"; b.className = "um-loc"; b.setAttribute("aria-label", "Use my current location");
      b.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/></svg>';
      b.onclick = (e) => { e.stopPropagation(); locate().then((p) => { if (!p) return; W.pin("me", p, { kind: "me", z: 50, nofit: 1 }); W.view(p, Math.max(W.zoom() || 0, 15)); emit("locate", p); }); };
      el.appendChild(b);
    }
    if (o.fit && o.fit.length) W.fit(o.fit, o.pad, o.maxZoom);
    return W;
  }

  function locate(opts) {
    return new Promise((ok) => {
      if (!navigator.geolocation) return ok(null);
      navigator.geolocation.getCurrentPosition((p) => ok({ lat: p.coords.latitude, lng: p.coords.longitude, acc: Math.round(p.coords.accuracy || 0) }), () => ok(null),
        Object.assign({ enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }, opts || {}));
    });
  }

  /* ---------- routes: our server asks Google Routes (server key) or answers with a gentle curve and a city-speed ETA ---------- */
  const RC = new Map();
  function curve(a, b, n) {
    a = P(a); b = P(b); if (!a || !b) return [];
    n = n || 24; const mx = (a.lat + b.lat) / 2, my = (a.lng + b.lng) / 2, dx = b.lat - a.lat, dy = b.lng - a.lng, c = { lat: mx - dy * 0.18, lng: my + dx * 0.18 }, out = [];
    for (let i = 0; i <= n; i++) { const t = i / n, u = 1 - t; out.push({ lat: u * u * a.lat + 2 * u * t * c.lat + t * t * b.lat, lng: u * u * a.lng + 2 * u * t * c.lng + t * t * b.lng }); }
    return out;
  }
  async function route(from, to, mode) {
    from = P(from); to = P(to); if (!from || !to) return null;
    const k = [from.lat.toFixed(3), from.lng.toFixed(3), to.lat.toFixed(4), to.lng.toFixed(4), mode || ""].join(",");
    const hit = RC.get(k); if (hit && Date.now() - hit.t < 90000) return hit.v;
    let v = null;
    try {
      const r = await fetch(`/api/v1/geo/route?from=${from.lat.toFixed(5)},${from.lng.toFixed(5)}&to=${to.lat.toFixed(5)},${to.lng.toFixed(5)}${mode ? "&mode=" + mode : ""}`, { credentials: "same-origin", headers: { "x-tht": "1" } });
      if (r.ok) { const j = await r.json(); if (j && j.path && j.path.length > 1) v = { path: j.path.map((p) => ({ lat: p[0], lng: p[1] })), km: j.km, min: j.min, src: j.src }; }
    } catch (_) {}
    if (!v) { const d = km(from, to) || 0; v = { path: curve(from, to), km: Math.round(d * 1.3 * 10) / 10, min: Math.max(2, Math.round(d * 1.3 / 22 * 60)), src: "line" }; }
    RC.set(k, { t: Date.now(), v }); if (RC.size > 60) RC.delete(RC.keys().next().value);
    return v;
  }

  /* ---------- live tracking (technician on the way, rider with the medicines, donor going to the hospital) ---------- */
  async function track(el, o) {
    o = o || {};
    const M = await map(el, { center: o.them || o.home || o.store || o.center, zoom: 15, interactive: o.interactive !== false, controls: false, pad: o.pad || 56, maxZoom: 17, gesture: o.gesture || "greedy" });
    let last = null, lastT = 0, fitted = false, home = P(o.home), store = P(o.store), them = null, busy = false;
    const who = o.who || (o.kind === "lab" ? "tech" : "rider");
    async function routeNow(force) {
      const from = them || store; if (!from || !home) { M.unline("route"); return; }
      if (!force && last && km(last, from) < 0.12 && Date.now() - lastT < 90000) return;
      if (busy) return; busy = true; last = from; lastT = Date.now();
      try {
        const r = await route(from, home, o.mode);
        if (!r) return;
        if (them) { M.line("route", r.path, {}); o.onEta && o.onEta(r.min, r.km, r.src); }
        else M.line("route", r.path, { dash: true });
      } finally { busy = false; }
    }
    const T = {
      map: M,
      update(d) {
        d = d || {};
        if (d.home !== undefined) home = P(d.home) || home;
        if (d.store !== undefined) store = P(d.store) || store;
        const t = P(d.them);
        if (store) M.pin("store", store, { kind: o.kind === "lab" ? "lab" : o.kind === "pharmacy" ? "pharmacy" : o.kind || "store", title: o.storeName || "", z: 2 });
        if (home) M.pin("home", home, { kind: o.homeKind || "home", title: "Your address", z: 3, label: o.homeLabel });
        if (t) { M.pin("them", t, { kind: who, z: 10, anim: them ? 1200 : 0, title: o.whoName || "" }); them = t; }
        else if (them && d.them === null) { M.unpin("them"); them = null; }
        routeNow();
        if (!fitted) { fitted = true; setTimeout(() => M.fitAll(o.pad || 56), 0); }
        else if (them && !M.inView(them)) M.fitAll(o.pad || 56);
      },
      refit() { M.fitAll(o.pad || 56); },
      destroy() { M.destroy(); },
    };
    T.update({ them: o.them, home: o.home, store: o.store });
    return T;
  }

  /* ---------- nearby list + map: one selection, two views ---------- */
  const LREG = new Map();   // key → list map: a page that redraws keeps its map
  async function list(el, items, o) {
    o = o || {};
    const was = o.key && LREG.get(o.key);
    if (was) {
      Object.assign(was.o, o);
      if (getComputedStyle(el).position === "static") el.style.position = "relative";
      if (was.L.map.host.parentNode !== el) { el.innerHTML = ""; el.appendChild(was.L.map.host); if (was.loc) el.appendChild(was.loc); }
      was.L.map.resize(); was.L.set(items); was.L.bind();
      if (o.selected != null) was.L.select(o.selected);
      return was.L;
    }
    const M = await map(el, { center: o.center || (items[0] && items[0]) || null, zoom: 14, interactive: o.interactive !== false, locate: !!o.locate, pad: o.pad || 44, maxZoom: o.maxZoom || 16 });
    const root = () => (typeof o.listRoot === "string" ? document.querySelector(o.listRoot) : o.listRoot) || document;
    const card = (id) => root().querySelector(`[data-umid="${window.CSS && window.CSS.escape ? window.CSS.escape(String(id)) : String(id).replace(/["\\]/g, "")}"]`);
    function mark(id, scroll) {
      root().querySelectorAll(".um-sel[data-umid]").forEach((x) => x.classList.remove("um-sel"));
      const c = id != null && card(id); if (c) { c.classList.add("um-sel"); if (scroll) try { c.scrollIntoView({ block: "nearest", inline: "center", behavior: "smooth" }); } catch (_) {} }
    }
    const L = {
      map: M,
      set(rows) {
        M.pins((rows || []).filter((x) => P(x)).map((x) => ({ id: String(x.id), lat: x.lat, lng: x.lng, kind: x.kind || o.kind || "place", title: x.name || x.title || "", label: x.label, z: x.partner ? 3 : 2,
          onClick: (id) => { L.select(id, true); o.onPin && o.onPin(id); } })), (id) => id === "me" || id === "you");
        if (o.me && P(o.me)) M.pin("you", o.me, { kind: "me", z: 40 });
        const pts = (rows || []).map(P).filter(Boolean).slice(0, o.fitN || 8); if (o.me && P(o.me)) pts.push(P(o.me));
        if (pts.length) M.fit(pts, o.pad || 44, o.maxZoom || 16);
        return L;
      },
      select(id, scroll) { M.select(id); mark(id, scroll); o.onSelect && o.onSelect(id); return L; },
      bind() {   // a tap on a card selects its pin (the card's own button still does its job)
        root().querySelectorAll("[data-umid]").forEach((c) => {
          if (c.__um) return; c.__um = 1;
          const go = () => { M.select(c.dataset.umid); mark(c.dataset.umid); };   // the card keeps its own action
          c.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") go(); });
          c.addEventListener("focus", go);
          c.addEventListener("click", go, true);
        });
        return L;
      },
    };
    L.set(items); L.bind();
    if (o.selected != null) L.select(o.selected);
    if (o.key) { LREG.set(o.key, { L, o, loc: el.querySelector(".um-loc") }); if (LREG.size > 20) LREG.delete(LREG.keys().next().value); }
    return L;
  }

  /* ---------- small map from a data-umap attribute (server pages and HTML strings) ---------- */
  const REG = new Map();   // key → {host, M}: a screen that redraws keeps its map (and Google bills one map load, not one per redraw)
  function spec(el) { try { return JSON.parse(el.getAttribute("data-umap") || "{}"); } catch (_) { return null; } }
  function applySpec(M, s, first) {
    const pins = (s.p || []).map((x, i) => ({ id: x[5] != null ? String(x[5]) : "p" + i, lat: x[0], lng: x[1], kind: x[2] || "place", label: x[3] || "", title: x[4] || "", n: x[6], first: x[7] }));
    M.pins(pins);
    if (s.ci) M.circle("ci", [s.ci[0], s.ci[1]], s.ci[2], { fill: s.ci[3] }); else M.uncircle("ci");
    if (s.l && s.l.length > 1) M.line("l", s.l, { dash: !!s.dash }); else M.unline("l");
    if (s.rt) {
      const [a, b] = s.rt;
      route(a, b, s.mode).then((r) => { if (!r) return; M.line("rt", r.path, { dash: !!s.rtDash }); if (s.eta) { const t = document.querySelector(s.eta); if (t) t.textContent = `${r.min} min · ${r.km} km`; } });
    } else M.unline("rt");
    const ps = pins.map(P).filter(Boolean); if (s.l) ps.push(...s.l.map(P).filter(Boolean)); if (s.rt) ps.push(...s.rt.map(P).filter(Boolean));
    if (s.ci) { const d = s.ci[2] / 111320, c = P(s.ci); if (c) ps.push({ lat: c.lat + d, lng: c.lng }, { lat: c.lat - d, lng: c.lng }, { lat: c.lat, lng: c.lng + d / Math.cos(c.lat * Math.PI / 180) }, { lat: c.lat, lng: c.lng - d / Math.cos(c.lat * Math.PI / 180) }); }
    if (first || s.refit) { if (ps.length > 1) M.fit(ps, s.pad || 36, s.z || 16); else if (ps.length || s.c) M.view(ps[0] || s.c, s.z || 15, false); }
  }
  async function hydrate(el) {
    if (!el || el.__um || !el.isConnected) return;
    const s = spec(el); if (!s) return; el.__um = 1;
    const k = s.k && String(s.k), was = k && REG.get(k);
    if (was) {   // the screen redrew: move the live map into the new element and update what it shows
      el.classList.add("um-on"); if (getComputedStyle(el).position === "static") el.style.position = "relative";
      el.appendChild(was.host); was.M.resize(); const sig = JSON.stringify([s.p && s.p.map((x) => x[5] != null ? x[5] : x[2]), s.c]);
      applySpec(was.M, s, sig !== was.sig); was.sig = sig; return;
    }
    const c0 = P(s.c) || (s.p && s.p[0] && P(s.p[0])) || null;
    let M;
    try { M = await map(el, { center: c0, zoom: s.z || 15, interactive: !!s.i, controls: !!s.i && !s.nz, locate: !!s.me, gesture: s.g || "cooperative" }); } catch (_) { el.__um = 0; return; }
    el.classList.add("um-on");
    applySpec(M, s, true);
    if (k) { REG.set(k, { host: M.host, M, sig: JSON.stringify([s.p && s.p.map((x) => x[5] != null ? x[5] : x[2]), s.c]) }); if (REG.size > 30) REG.delete(REG.keys().next().value); }
  }
  function scan(root) {
    if (!root || root.nodeType !== 1) return;
    if (root.hasAttribute && root.hasAttribute("data-umap")) hydrate(root);
    root.querySelectorAll && root.querySelectorAll("[data-umap]").forEach(hydrate);
  }
  function watch() {
    scan(document.body);
    try { new MutationObserver((ms) => ms.forEach((m) => m.addedNodes.forEach(scan))).observe(document.body, { childList: true, subtree: true }); } catch (_) {}
  }
  // builds the attribute for HTML strings:  `<div class="x" ${UMap.attr({...})}>…static…</div>`
  const attr = (s) => `data-umap="${esc(JSON.stringify(s))}"`;

  const dirUrl = (p, mode) => { p = P(p); return p ? `https://www.google.com/maps/dir/?api=1&destination=${p.lat.toFixed(6)},${p.lng.toFixed(6)}${mode ? "&travelmode=" + mode : ""}` : "#"; };
  const viewUrl = (p, q) => { p = P(p); return p ? `https://www.google.com/maps/search/?api=1&query=${q ? encodeURIComponent(q) : p.lat.toFixed(6) + "," + p.lng.toFixed(6)}` : "#"; };

  window.UMap = { map, track, list, route, curve, pin: (k, o) => pinSvg(k, o).svg, pinSize: pinSvg, google, config, locate, km, attr, hydrate, scan, dirUrl, viewUrl, STYLE, STYLE_PICK, BLUE, KIND };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", watch); else watch();
})();
