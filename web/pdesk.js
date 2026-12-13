/* Shop desk for the partner portal (r178): Counter, Stock, Purchases, Records and the owner's morning brief.
   Loaded after the portal's main script; uses its globals ($, E, api, toast, uhDlg, VIEWS, ME, view, render).
   Layout rules: every card is drawn at its final size first (skeletons hold the space), so nothing jumps when
   data arrives; search runs on the shelf kept on this device, so typing never waits for the network; bills made
   with no internet are kept on this device and sent, once each, when it is back. */
(function () {
  'use strict';
  const R = n => '₹' + Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 2, minimumFractionDigits: Number(n) % 1 ? 2 : 0 });
  const R0 = n => '₹' + Math.round(Number(n || 0)).toLocaleString('en-IN');
  const own = () => ME && (ME.user.role === 'owner' || ME.user.role === 'manager');
  const SID = () => (ME && ME.store && ME.store.id) || 'x';
  const LS = { get(k, d) { try { const v = localStorage.getItem(k + SID()); return v ? JSON.parse(v) : d } catch (e) { return d } },
               set(k, v) { try { localStorage.setItem(k + SID(), JSON.stringify(v)) } catch (e) {} } };
  const mon = e => { if (!e) return '—'; const [y, m] = e.split('-'); return new Date(+y, +m - 1, 1).toLocaleDateString('en-IN', { month: 'short', year: 'numeric' }) };
  const ago = d => d < 0 ? 'expired' : d <= 31 ? `${d} days` : `${Math.round(d / 30.4)} month${Math.round(d / 30.4) === 1 ? '' : 's'}`;
  const devId = () => { let d = localStorage.getItem('uh-desk-dev'); if (!d) { d = Math.random().toString(36).slice(2, 8); localStorage.setItem('uh-desk-dev', d) } return d };
  const CHECK = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
  const SRCH = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#646D7E" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>';

  // phones: every desk table reads as a stack of rows (label · value), never a sideways scroll with cut columns
  function label(root) {
    root.querySelectorAll('table.dk-t:not(.dk-rt)').forEach(t => {
      const hs = [...t.querySelectorAll('thead th')].map(h => h.textContent.trim());
      t.querySelectorAll('tbody tr').forEach(tr => [...tr.children].forEach((td, i) => { if (!td.dataset.l) td.dataset.l = hs[i] || '' }));
    });
  }
  let labelling = false;
  function css() {
    if (!labelling) { labelling = true; new MutationObserver(() => { const m = document.getElementById('main'); if (m) label(m) }).observe(document.body, { childList: true, subtree: true }) }
    if (document.getElementById('dkcss')) return;
    const st = document.createElement('style'); st.id = 'dkcss';
    st.textContent = `
.dk{color:#0B1220;padding-bottom:96px}.dk *{box-sizing:border-box}
.dk-h{display:flex;align-items:flex-end;justify-content:space-between;gap:12px 16px;flex-wrap:wrap;margin:0 0 22px}
.dk-eb{font-size:13px;font-weight:700;letter-spacing:.06em;color:#1D5BD8;text-transform:uppercase}
.dk-h h1{margin:8px 0 0!important;font-size:44px!important;line-height:1.05!important;letter-spacing:-.03em!important;font-weight:800!important}
.dk-c{background:#fff;border-radius:26px;box-shadow:0 10px 30px rgba(20,24,40,.06)}
.dk-pl{display:inline-flex;align-items:center;gap:6px;padding:5px 11px;border-radius:999px;font-size:13px;font-weight:600;white-space:nowrap;line-height:1.3}
.dk-pl.g{background:#E7F6EC;color:#116634}.dk-pl.a{background:#FFF4E0;color:#8A4B00}.dk-pl.r{background:#FDECEA;color:#B42318}.dk-pl.n{background:#F1F3F7;color:#5B6474}.dk-pl.t{background:#E8EFFD;color:#1D5BD8}.dk-pl.o{background:#FFF4E0;color:#B45309}
.dk-b{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:48px;padding:0 22px;border-radius:14px!important;border:0;font:700 15.5px/1.2 inherit;font-family:inherit;cursor:pointer;white-space:nowrap;background:#E6E9EF;color:#0B1220;text-decoration:none}
.dk-b.p{background:linear-gradient(180deg,#2E6BF0,#1A4FC4);color:#fff;box-shadow:0 8px 18px rgba(29,91,216,.28)}.dk-b.v{background:#1D5BD8;color:#fff}.dk-b.q{background:none;color:#5B6474;padding:0 12px}.dk-b.r{background:#B42318;color:#fff}
.dk-b.sm{min-height:40px;padding:0 16px;font-size:14px;border-radius:12px!important}.dk-b:disabled{opacity:.45;cursor:default}.dk-b.w{width:100%;white-space:normal;text-align:center;padding-top:10px;padding-bottom:10px}
.dk-team-tl .empty{min-height:0!important;height:auto!important;padding:28px 20px!important}
.dk-rsl{min-height:300px}
@media (max-width:700px){.dk-rsl{min-height:0}table.dk-rt{min-width:0!important}table.dk-rt thead{display:none}table.dk-rt tr{display:grid;grid-template-columns:1fr auto auto;gap:6px 10px;align-items:center;padding:12px 0;border-top:1px solid rgba(0,0,0,.07)}table.dk-rt tbody tr:first-child{border-top:0}table.dk-rt td{display:block;padding:0!important;border:0!important}table.dk-rt td:first-child{grid-column:1/-1}table.dk-rt td:nth-child(2){grid-row:2;grid-column:1}table.dk-rt td.u{grid-row:2;grid-column:2}table.dk-rt td.r{grid-row:2;grid-column:3}table.dk-rt td.rf{grid-row:3;grid-column:1;font-size:13px!important}table.dk-rt td.ls{grid-row:3;grid-column:2/-1;font-size:13px!important;text-align:right}table.dk-rt td.rf::before,table.dk-rt td.ls::before{content:attr(data-l) ' · ';color:#7A8394}}
@media (max-width:900px){.dk-tw{overflow:visible!important;margin:0!important}table.dk-t:not(.dk-rt){min-width:0!important;width:100%;display:block}table.dk-t:not(.dk-rt) thead{display:none}table.dk-t:not(.dk-rt) tbody,table.dk-t:not(.dk-rt) tr{display:block}table.dk-t:not(.dk-rt) tr{padding:12px 0;border-top:1px solid rgba(0,0,0,.07)}table.dk-t:not(.dk-rt) tbody tr:first-child{border-top:0}table.dk-t:not(.dk-rt) td{display:grid;grid-template-columns:minmax(0,40%) minmax(0,1fr);justify-items:end;align-items:center;column-gap:12px;row-gap:2px;padding:3px 0!important;border:0!important;text-align:right;min-height:0;white-space:normal}table.dk-t:not(.dk-rt) td>*{grid-column:2}table.dk-t:not(.dk-rt) td::before{content:attr(data-l);color:#7A8394;font-size:13px;font-weight:600;text-align:left;justify-self:start;grid-column:1;grid-row:1/span 3}table.dk-t:not(.dk-rt) td:first-child{display:flex;flex-direction:column;align-items:flex-start;text-align:left;padding-bottom:4px!important}table.dk-t:not(.dk-rt) td:first-child *{text-align:left}.dk-ed table.dk-t td input{width:100%!important;justify-self:stretch}table.dk-t:not(.dk-rt) td:first-child::before{content:none}table.dk-t:not(.dk-rt) td[data-l=""]::before{content:none}table.dk-t:not(.dk-rt) td[data-l=""]{grid-template-columns:1fr}table.dk-t:not(.dk-rt) td[data-l=""]>*{grid-column:1}table.dk-t:not(.dk-rt) td .dk-in{width:100%!important;max-width:none}table.dk-t:not(.dk-rt) td:first-child>*{grid-column:auto}}
.dk-pg{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px}
.dk-row{display:flex;flex-wrap:wrap;gap:20px;align-items:flex-start}
.dk-main{flex:999 1 560px;min-width:0;display:flex;flex-direction:column;gap:16px}.dk-side{flex:1 1 360px;min-width:0}
.dk-k{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px}
.dk-k>div{padding:20px 22px}.dk-k small{display:block;font-size:14.5px;color:#5B6474;font-weight:600}.dk-k b{display:block;font-size:36px;font-weight:800;letter-spacing:-.02em;margin:6px 0 2px;line-height:1.1}.dk-k span{display:block;font-size:13.5px;color:#5B6474}
.dk-tw{overflow-x:auto;margin-top:10px}
table.dk-t{display:table!important;width:100%;border-collapse:collapse;font-size:15px!important}
.dk-t th{padding:10px 10px 10px 0;font-size:12.5px;font-weight:700;letter-spacing:.04em;color:#646D7E;text-align:left;text-transform:uppercase;white-space:nowrap}
.dk-t td{padding:14px 10px 14px 0!important;border-top:1px solid rgba(0,0,0,.07);vertical-align:middle;font-size:15px!important;background:none!important}
.dk-t td small{display:block;font-size:13px;color:#646D7E}.dk-t .r{text-align:right}
.dk-in{width:100%;min-height:50px;border-radius:16px;border:0;background:#F1F3F7;padding:0 16px;font:600 16px inherit;font-family:inherit;outline:0}
.dk-in:focus{box-shadow:0 0 0 2px #1D5BD8 inset}
.dk-lb{display:block;font-size:13px;font-weight:700;color:#5B6474;margin:0 0 8px}
.dk-seg{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);background:#E6E9EF;border-radius:999px;padding:4px;gap:4px}
.dk-seg button{min-height:42px;border:0;border-radius:999px;background:none;font:600 15px inherit;font-family:inherit;color:#5B6474;cursor:pointer;white-space:nowrap;padding:0 12px}
.dk-seg button[aria-selected=true]{background:#fff;color:#0B1220;font-weight:700;box-shadow:0 1px 3px rgba(0,0,0,.1)}
.dk-chips{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.dk-chip{border:0;border-radius:999px;min-height:38px;padding:0 16px;font:600 14px inherit;font-family:inherit;background:#F1F3F7;color:#0B1220;cursor:pointer;white-space:nowrap}
.dk-chip[aria-pressed=true]{background:#0B1220;color:#fff}
.dk-qt{display:inline-flex;align-items:center;gap:2px;background:#F1F3F7;border-radius:999px;padding:3px}
.dk-qt button{width:36px;height:36px;border-radius:50%;border:0;background:#fff;font:700 17px inherit;font-family:inherit;cursor:pointer;color:#0B1220}
.dk-qt b{min-width:30px;text-align:center}
.dk-sw{width:51px;height:31px;border-radius:999px;border:0;background:#D5D9E1;position:relative;flex:none;cursor:pointer;transition:background .2s}
.dk-sw::before{content:'';position:absolute;left:2px;top:2px;width:27px;height:27px;border-radius:50%;background:#fff;box-shadow:0 2px 4px rgba(0,0,0,.2);transition:transform .2s}
.dk-sw[aria-checked=true]{background:#16A34A}.dk-sw[aria-checked=true]::before{transform:translateX(20px)}
.dk-ck{width:26px;height:26px;border-radius:50%;border:2px solid #B9C0CC;background:#fff;flex:none;display:inline-flex;align-items:center;justify-content:center;cursor:pointer;padding:0}
.dk-ck[aria-checked=true]{border:0;background:#16A34A}.dk-ck.o[aria-checked=false]{border-color:#B45309}
.dk-ai{display:flex;gap:14px;align-items:center;flex-wrap:wrap;padding:16px 20px;border-radius:24px;background:#E8EFFD;font-size:15px;line-height:1.45}
.dk-ai>i{color:#1D5BD8;font-style:normal;font-size:18px}
.dk-sk{border-radius:26px;background:linear-gradient(90deg,#fff,#F6F7FA,#fff);background-size:200% 100%;animation:dksk 1.4s infinite}
@keyframes dksk{to{background-position:-200% 0}}
@media (prefers-reduced-motion:reduce){.dk-sk{animation:none}}
.dk-line{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr) auto minmax(80px,auto);gap:12px;align-items:center;padding:14px 0;border-top:1px solid rgba(0,0,0,.07)}
.dk-line .nm b{display:block}.dk-line .nm small,.dk-line .bt{font-size:13px;color:#646D7E}.dk-line .am{text-align:right;font-weight:700}
.dk-res{display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px;padding:12px 14px;border-radius:20px}
.dk-res .nm{flex:1 1 240px;min-width:0}.dk-res .nm b{display:block;font-size:16px}.dk-res .nm small{display:block;font-size:13.5px;color:#5B6474;margin-top:2px}
.dk-res .pr{font-weight:700;font-size:16px;min-width:70px;text-align:right;margin-left:auto}
.dk-res.on{background:#F3F8F7}
.dk-sum{display:flex;flex-direction:column;gap:9px;font-size:15px;border-top:1px solid rgba(0,0,0,.07);padding-top:14px}
.dk-sum>div{display:flex;justify-content:space-between;gap:10px}.dk-sum span:first-child{color:#5B6474}
.dk-off{display:flex;gap:10px;align-items:center;padding:12px 16px;border-radius:20px;background:#3D4654;color:#fff;margin:0 0 16px;font-size:14px;line-height:1.35}
.dk-note{font-size:12.5px;color:#646D7E;line-height:1.45;margin:0}
.dk-sheet{position:fixed;inset:0;z-index:80;background:rgba(20,24,40,.32);display:flex;align-items:center;justify-content:center;padding:16px}
.dk-sheet>div{background:#fff;border-radius:28px;width:min(560px,100%);max-height:calc(100vh - 32px);overflow-y:auto;padding:24px;box-shadow:0 24px 60px rgba(20,24,40,.25)}
.dk-sheet h2{margin:0 0 14px;font-size:22px;letter-spacing:-.02em}
.dk-grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px}
.dk-ed input{width:100%;min-height:38px;border-radius:12px;border:0;background:#F1F3F7;padding:0 8px;font:600 14.5px inherit;font-family:inherit}
.dk-ed tr.ck td{background:#FFF4E0!important}.dk-ed tr.ck input.ck{box-shadow:0 0 0 2px #8A4B00 inset}
.dk-ph{aspect-ratio:3/4;border-radius:18px;background:#E6E9EF;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:8px;color:#646D7E;font-size:14px;font-weight:600;overflow:hidden}
.dk-ph img{width:100%;height:100%;object-fit:contain;background:#fff}
@media (max-width:700px){
 .dk-h{flex-direction:column;align-items:flex-start}
 .dk-h h1{font-size:34px!important}
 .dk-line{grid-template-columns:minmax(0,1fr) auto;grid-template-areas:"n q" "b a"}
 .dk-line .nm{grid-area:n}.dk-line .bt{grid-area:b}.dk-line .dk-qt{grid-area:q}.dk-line .am{grid-area:a}
 .dk-k b{font-size:30px}
}`;
    document.head.appendChild(st);
  }

  function shell(eb, title, right, body) {
    css();
    $('#main').innerHTML = `<div class="dk"><div class="dk-h"><div><div class="dk-eb">${E(eb)}</div><h1>${E(title)}</h1></div><div class="dk-chips" id="dkhr" style="min-height:30px">${right || '<span class="dk-pl n" style="visibility:hidden" aria-hidden="true">·</span>'}</div></div>${body}</div>`;
  }
  function sheet(html) {
    const d = document.createElement('div'); d.className = 'dk-sheet'; d.innerHTML = `<div role="dialog" aria-modal="true">${html}</div>`;
    d.addEventListener('click', e => { if (e.target === d) d.remove() });
    d.addEventListener('keydown', e => { if (e.key === 'Escape') d.remove() });
    document.body.appendChild(d);
    const f = d.querySelector('input,button'); if (f) f.focus();
    return d;
  }
  const offline = e => !navigator.onLine || (e && (e instanceof TypeError || /fetch|network/i.test(e.message || '')));

  // ----------------------------------------------------------------------------------------- the shelf on this device
  let CAT = null;
  async function shelf(force) {
    if (!CAT) CAT = LS.get('uh-desk-cat-', null);
    if (CAT && !force && Date.now() / 1000 - (CAT.t || 0) < 60) return CAT;
    try { const r = await api('/desk/catalog'); CAT = r; LS.set('uh-desk-cat-', r) } catch (e) { if (!CAT) CAT = { items: [], store: {} } }
    return CAT;
  }
  function findMeds(q) {
    q = (q || '').trim().toLowerCase(); const items = (CAT && CAT.items) || [];
    if (!q) return [];
    return items.filter(x => x.name.toLowerCase().includes(q) || (x.salt || '').toLowerCase().includes(q) || x.sku.toLowerCase() === q)
      .sort((a, b) => (b.name.toLowerCase().startsWith(q) - a.name.toLowerCase().startsWith(q)) || ((a.qty <= 0) - (b.qty <= 0)) || a.name.localeCompare(b.name)).slice(0, 6);
  }

  // ----------------------------------------------------------------------------------------- offline queue
  const Q = { list() { return LS.get('uh-desk-q-', []) }, save(l) { LS.set('uh-desk-q-', l) } };
  let syncing = false;
  async function sync() {
    if (syncing || !navigator.onLine) return; const l = Q.list(); if (!l.length) return;
    syncing = true; let sent = 0;
    for (const b of l.slice()) {
      try { await api('/desk/bills', { method: 'POST', body: b }); sent++; Q.save(Q.list().filter(x => x.offlineId !== b.offlineId)) }
      catch (e) { if (offline(e)) break; Q.save(Q.list().filter(x => x.offlineId !== b.offlineId)); toast('A saved bill could not be sent: ' + e.message) }
    }
    syncing = false;
    if (sent) { toast(`${sent} saved bill${sent > 1 ? 's' : ''} sent`); shelf(true); if (view === 'counter') counterTop() }
  }
  addEventListener('online', () => { sync(); if (view === 'counter') counterTop() });
  addEventListener('offline', () => { if (view === 'counter') counterTop() });
  setInterval(sync, 30000);

  // ----------------------------------------------------------------------------------------- Counter
  const CT = { cart: [], disc: 0, pay: 'upi', phone: '', app: false, send: true, rx: { seen: false, patient: '', doctor: '', reg: '', address: '' }, q: '', sel: 0 };
  const sched = sku => { const x = ((CAT && CAT.items) || []).find(i => i.sku === sku); return x ? x.schedule : '' };
  function totals() {
    let mrp = 0, tax = 0; const d = CT.disc / 100;
    for (const l of CT.cart) { const g = l.mrp * l.qty, n = g - g * d; mrp += g; tax += n - n / (1 + (l.gst || 5) / 100) }
    const disc = Math.round(mrp * d * 100) / 100, net = mrp - disc, total = Math.round(net);
    return { mrp, disc, tax: Math.round(tax * 100) / 100, round: Math.round((total - net) * 100) / 100, total };
  }
  VIEWS.counter = async () => {
    shell(`${new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'short' })} · ${ME.store.name}`, 'Counter', '',
      `<div id="dkoffbar"></div><div class="dk-row"><section class="dk-main">
        <label class="dk-c" style="display:flex;align-items:center;gap:12px;padding:0 20px;min-height:62px">${SRCH}<span class="sr-only" style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)">Find a medicine</span>
          <input id="dkq" autocomplete="off" placeholder="Type a medicine or scan its barcode" style="flex:1;min-width:0;border:0;outline:0;font:600 18px inherit;font-family:inherit;background:none;min-height:60px" value="${E(CT.q)}"></label>
        <div class="dk-c" id="dkres" style="padding:8px;min-height:84px"></div>
        <div class="dk-c" style="padding:22px 24px;min-height:220px"><div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap"><h2 style="margin:0;font-size:20px;letter-spacing:-.01em" id="dkbt">This bill</h2><div class="dk-chips"><button class="dk-b q sm" id="dkhold">Hold bill</button></div></div><div id="dkcart"></div></div>
      </section><div class="dk-c dk-side" id="dkpay" style="padding:24px;display:flex;flex-direction:column;gap:16px"></div></div>`);
    await shelf();
    counterTop(); drawRes(); drawCart(); drawPay();
    const q = $('#dkq');
    q.oninput = () => { CT.q = q.value; CT.sel = 0; drawRes() };
    q.onkeydown = e => {
      const m = findMeds(CT.q);
      if (e.key === 'ArrowDown') { CT.sel = Math.min(m.length - 1, CT.sel + 1); drawRes(); e.preventDefault() }
      else if (e.key === 'ArrowUp') { CT.sel = Math.max(0, CT.sel - 1); drawRes(); e.preventDefault() }
      else if (e.key === 'Enter' && m[CT.sel]) { add(m[CT.sel]); e.preventDefault() }
    };
    $('#dkhold').onclick = hold;
    if (!('ontouchstart' in window)) q.focus();
    shelf(true).then(() => { drawRes() });
    sync();
  };
  async function counterTop() {
    const qn = Q.list().length, bar = $('#dkoffbar');
    if (bar) bar.innerHTML = !navigator.onLine ? `<div class="dk-off" role="status"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M2 8.5a15 15 0 0 1 20 0M5.5 12a10 10 0 0 1 13 0M9 15.5a5 5 0 0 1 6 0M12 19h.01M3 3l18 18"/></svg><span style="flex:1"><b>No internet.</b> Keep billing. Bills are saved on this device and sent when you’re back${qn ? ` · ${qn} waiting` : ''}.</span></div>`
      : qn ? `<div class="dk-off" role="status" style="background:#FFF4E0;color:#6B3F00"><span style="flex:1"><b>${qn} saved bill${qn > 1 ? 's' : ''}</b> waiting to send.</span><button class="dk-b sm" id="dksync">Send now</button></div>` : '';
    const sb = $('#dksync'); if (sb) sb.onclick = sync;
    const held = LS.get('uh-desk-hold-', []), hr = $('#dkhr');
    let day = null; try { if (navigator.onLine) day = await api('/desk/bills') } catch (e) {}
    if (!hr) return;
    hr.innerHTML = (day ? `<button class="dk-pl g" id="dkday" style="border:0;cursor:pointer;min-height:32px" aria-label="Today's bills: reprint or cancel">${day.count} bill${day.count === 1 ? '' : 's'} today${own() ? ' · ' + R0(day.total) : ''}</button>` : '') +
      (held.length ? `<button class="dk-pl a" id="dkheld" style="border:0;cursor:pointer;min-height:32px">${held.length} held bill${held.length > 1 ? 's' : ''}</button>` : '');
    const hb = $('#dkheld'); if (hb) hb.onclick = pickHeld;
    const db = $('#dkday'); if (db) db.onclick = todaysBills;
  }
  // today's bills: reprint one, or cancel a wrong one (its strips go back on their own batches; the bill stays in
  // the register marked cancelled). Staff can cancel within an hour of billing; after that the owner does it.
  const PAYN = { upi: 'UPI', cash: 'Cash', card: 'Card', online: 'Online', uhqr: 'Urban Health QR', credit: 'Credit' };
  async function todaysBills() {
    let day; try { day = await api('/desk/bills') } catch (e) { toast(e.message); return }
    const now = Date.now() / 1000, t = x => new Date(x * 1000).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' });
    const d = sheet(`<h2>Today's bills</h2><p class="dk-note" style="margin:-6px 0 10px">${day.count} bill${day.count === 1 ? '' : 's'}${own() ? ' · ' + R0(day.total) : ''} · cancelled bills stay in the register</p>
      ${day.bills.length ? day.bills.map((b, i) => {
        const late = !own() && now - b.t > 3600;
        return `<div style="display:flex;align-items:center;gap:12px;padding:12px 0;border-top:1px solid rgba(0,0,0,.07)${b.cancelled ? ';opacity:.6' : ''}"><div style="flex:1;min-width:0">
          <b>Bill ${E(b.no)} · ${R0(b.total)}</b> ${b.cancelled ? '<span class="dk-pl r">Cancelled</span>' : `<span class="dk-pl n">${E(PAYN[b.pay] || b.pay)}</span>`}
          <div class="dk-note" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${E(t(b.t))} · ${E(b.lines.map(l => l.name + ' × ' + l.qty).join(', '))}</div></div>
          <button class="dk-b sm q" data-pr="${i}">Reprint</button>${b.cancelled ? '' : `<button class="dk-b sm" data-cx="${i}" ${late ? 'disabled title="Bills older than an hour are cancelled by the owner"' : ''}>Cancel</button>`}</div>`;
      }).join('') : '<p class="dk-note">No bills yet today.</p>'}
      <div style="display:flex;justify-content:flex-end;margin-top:14px"><button class="dk-b sm q" data-x>Close</button></div>`);
    d.querySelector('[data-x]').onclick = () => d.remove();
    d.querySelectorAll('[data-pr]').forEach(b => b.onclick = () => printBill(day.bills[+b.dataset.pr]));
    d.querySelectorAll('[data-cx]').forEach(b => b.onclick = () => cancelBill(day.bills[+b.dataset.cx], d));
  }
  function cancelBill(b, list) {
    const paid = b.pay && b.pay !== 'cash' ? ` It was paid by ${E(b.pay === 'upi' ? 'UPI' : String(PAYN[b.pay] || b.pay).toLowerCase())}: return ${R0(b.total)} the same way.` : ` Return ${R0(b.total)} in cash.`;
    const d = sheet(`<h2>Cancel bill ${E(b.no)}?</h2><p style="margin:0 0 12px;font-size:15px;line-height:1.5">${R0(b.total)} · ${E(b.lines.map(l => l.name + ' × ' + l.qty).join(', '))}</p>
      <p class="dk-note" style="margin-bottom:14px">The strips go back on their own batches and the bill stays in the register, marked cancelled.${paid}</p>
      <label class="dk-note" for="dkcxr" style="display:block;margin-bottom:6px;font-weight:600;color:#0B1220">Why (optional)</label>
      <input id="dkcxr" class="dk-in" maxlength="120" placeholder="Wrong medicine, customer changed mind…" style="width:100%;box-sizing:border-box;min-height:46px;border:1px solid rgba(0,0,0,.14);border-radius:14px;padding:0 14px;font:inherit;font-size:15px">
      <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:18px;flex-wrap:wrap"><button class="dk-b sm q" data-k>Keep bill</button><button class="dk-b sm r" data-ok>Cancel bill</button></div>`);
    d.querySelector('[data-k]').onclick = () => d.remove();
    const ok = d.querySelector('[data-ok]');
    ok.onclick = async () => {
      ok.disabled = true;
      try {
        await api(`/desk/bills/${encodeURIComponent(b.id)}/cancel`, { method: 'POST', body: { reason: d.querySelector('#dkcxr').value } });
        d.remove(); if (list) list.remove(); toast(`Bill ${b.no} cancelled · strips back on the shelf`);
        counterTop(); shelf(true).then(drawRes);
      } catch (e) { toast(e.message); ok.disabled = false }
    };
  }
  function drawRes() {
    const el = $('#dkres'); if (!el) return; const m = findMeds(CT.q);
    if (!CT.q.trim()) {
      const often = ((CAT && CAT.items) || []).filter(x => x.qty > 0).sort((a, b) => b.perDay - a.perDay).slice(0, 6);
      el.innerHTML = often.length ? `<div style="padding:10px 12px"><div style="font-size:13px;font-weight:700;color:#646D7E;margin-bottom:8px">OFTEN SOLD</div><div class="dk-chips">${often.map(x => `<button class="dk-chip" data-sku="${E(x.sku)}">${E(x.name)}</button>`).join('')}</div></div>`
        : `<div style="padding:22px 14px;color:#646D7E;font-size:15px">Type a medicine name or salt. ${((CAT && CAT.items) || []).length ? '' : 'Your shelf is empty: add a purchase first.'}</div>`;
      el.querySelectorAll('[data-sku]').forEach(b => b.onclick = () => add(CAT.items.find(i => i.sku === b.dataset.sku)));
      return;
    }
    if (!m.length) { el.innerHTML = `<div style="padding:22px 14px;color:#646D7E;font-size:15px">Nothing on your shelf matches “${E(CT.q)}”.</div>`; return }
    el.innerHTML = m.map((x, i) => {
      const b = x.batches[0];
      return `<div class="dk-res ${i === CT.sel ? 'on' : ''}"><div class="nm"><b>${E(x.name)}</b><small>${[x.salt, b ? `Batch ${b.batch || '—'} · Exp ${mon(b.exp)}` : '', `${x.qty} in stock`].filter(Boolean).map(E).join(' · ')}</small></div>
        ${x.schedule === 'H1' ? '<span class="dk-pl r">Schedule H1</span>' : x.schedule === 'H' ? '<span class="dk-pl o">Needs prescription</span>' : ''}
        ${b && b.days <= 60 ? '<span class="dk-pl a">Sell first</span>' : ''}
        <div class="pr">${R(x.mrp)}</div><button class="dk-b sm ${i === CT.sel ? 'p' : ''}" data-i="${i}" ${x.qty <= 0 && navigator.onLine ? 'disabled' : ''}>${x.qty <= 0 ? 'Out' : 'Add'}</button></div>`;
    }).join('');
    el.querySelectorAll('[data-i]').forEach(b => b.onclick = () => add(m[+b.dataset.i]));
  }
  function add(x) {
    if (!x) return;
    if (x.schedule === 'X') { toast('Schedule X medicines use their own register, not a counter bill.'); return }
    const l = CT.cart.find(c => c.sku === x.sku);
    if (l) l.qty++; else CT.cart.push({ sku: x.sku, name: x.name, qty: 1, mrp: x.mrp, gst: (x.batches[0] && x.batches[0].gst) || 5, schedule: x.schedule, batch: x.batches[0] ? `${x.batches[0].batch || '—'} · ${mon(x.batches[0].exp)}` : '', soon: x.batches[0] && x.batches[0].days <= 60, form: x.form });
    CT.q = ''; const q = $('#dkq'); if (q) { q.value = ''; q.focus() }
    drawRes(); drawCart(); drawPay();
  }
  function drawCart() {
    const el = $('#dkcart'); if (!el) return; const n = CT.cart.length;
    $('#dkbt').textContent = n ? `This bill · ${n} medicine${n > 1 ? 's' : ''}` : 'This bill';
    $('#dkhold').disabled = !n;
    if (!n) { el.innerHTML = `<div style="padding:40px 8px 24px;text-align:center;color:#646D7E;font-size:15px">Add medicines from the search above.</div>`; return }
    el.innerHTML = `<div style="margin-top:8px">${CT.cart.map((l, i) => `<div class="dk-line"><div class="nm"><b>${E(l.name)}</b><small>${R(l.mrp)} each</small></div>
      <div class="bt">${l.soon ? `<span class="dk-pl a">${E(l.batch)} · sell first</span>` : E(l.batch || 'No batch details')}</div>
      <span class="dk-qt"><button aria-label="One less ${E(l.name)}" data-m="${i}">−</button><b>${l.qty}</b><button aria-label="One more ${E(l.name)}" data-p="${i}">+</button></span>
      <div class="am">${R(l.mrp * l.qty)}</div></div>`).join('')}</div>`;
    el.querySelectorAll('[data-m]').forEach(b => b.onclick = () => { const l = CT.cart[+b.dataset.m]; l.qty--; if (l.qty <= 0) CT.cart.splice(+b.dataset.m, 1); drawCart(); drawPay() });
    el.querySelectorAll('[data-p]').forEach(b => b.onclick = () => { const l = CT.cart[+b.dataset.p], it = ((CAT && CAT.items) || []).find(i => i.sku === l.sku); if (it && l.qty >= it.qty && navigator.onLine) { toast(`Only ${it.qty} in stock`); return } l.qty++; drawCart(); drawPay() });
  }
  function drawPay() {
    const el = $('#dkpay'); if (!el) return; const t = totals(), n = CT.cart.length;
    const rxs = CT.cart.filter(l => l.schedule === 'H' || l.schedule === 'H1'), h1 = CT.cart.some(l => l.schedule === 'H1');
    const caps = own() ? [0, 5, 10, 15] : [0, 5, 10];
    el.innerHTML = `<div><label for="dkph" class="dk-lb">Customer phone (optional)</label><input id="dkph" class="dk-in" inputmode="tel" autocomplete="off" placeholder="+91" value="${E(CT.phone)}"></div>
      ${CT.app ? `<div style="display:flex;gap:12px;align-items:center;padding:14px;border-radius:20px;background:#F3F8F7"><div style="flex:1;min-width:0"><b style="font-size:15px">Uses Urban Health</b><div style="font-size:13px;color:#5B6474">Send the bill to their app, for their medicines and reminders</div></div><button class="dk-sw" role="switch" aria-checked="${CT.send}" aria-label="Send the bill to their app" id="dksend"></button></div>` : ''}
      ${rxs.length ? `<div style="display:flex;gap:12px;align-items:flex-start;padding:14px;border-radius:20px;background:#FFF4E0"><button class="dk-ck o" role="checkbox" aria-checked="${CT.rx.seen}" aria-label="Prescription seen" id="dkrx">${CT.rx.seen ? CHECK : ''}</button><div style="font-size:14px;line-height:1.4"><b>${E(rxs.map(l => l.name).join(', '))} need${rxs.length === 1 ? 's' : ''} a prescription.</b> Tick when the pharmacist has seen it.</div></div>` : ''}
      ${h1 ? `<div style="display:flex;flex-direction:column;gap:10px;padding:14px;border-radius:20px;background:#FDECEA"><b style="font-size:14px;color:#5C1410">Schedule H1 register</b>
         <input class="dk-in" id="dkrp" placeholder="Patient’s name" value="${E(CT.rx.patient)}" style="background:#fff;min-height:44px">
         <input class="dk-in" id="dkra" placeholder="Patient’s address (area)" value="${E(CT.rx.address)}" style="background:#fff;min-height:44px">
         <div class="dk-grid2" style="grid-template-columns:repeat(auto-fit,minmax(140px,1fr))"><input class="dk-in" id="dkrd" placeholder="Doctor’s name" value="${E(CT.rx.doctor)}" style="background:#fff;min-height:44px"><input class="dk-in" id="dkrg" placeholder="Doctor’s reg. no." value="${E(CT.rx.reg)}" style="background:#fff;min-height:44px"></div></div>` : ''}
      <div><div class="dk-lb">Discount</div><div class="dk-seg" role="tablist" aria-label="Discount">${caps.map(c => `<button role="tab" aria-selected="${CT.disc === c}" data-d="${c}">${c}%</button>`).join('')}</div></div>
      <div class="dk-sum"><div><span>MRP total</span><span>${R(t.mrp)}</span></div>${t.disc ? `<div><span>Discount ${CT.disc}%</span><span style="color:#116634">− ${R(t.disc)}</span></div>` : ''}
        <div><span>GST included</span><span>${R(t.tax)}</span></div>${t.round ? `<div><span>Round off</span><span>${t.round > 0 ? '+' : '−'} ${R(Math.abs(t.round))}</span></div>` : ''}
        <div style="align-items:baseline;margin-top:4px"><b style="font-size:17px">To collect</b><b style="font-size:34px;letter-spacing:-.02em">${R0(t.total)}</b></div></div>
      <div class="dk-seg" role="tablist" aria-label="Payment">${['upi', 'cash', 'card'].map(p => `<button role="tab" aria-selected="${CT.pay === p}" data-pay="${p}">${p === 'upi' ? 'UPI' : p[0].toUpperCase() + p.slice(1)}</button>`).join('')}</div>
      <button class="dk-b p w" id="dkgo" style="min-height:54px;font-size:17px" ${n ? '' : 'disabled'}>${CT.pay === 'upi' ? 'Paid by UPI' : CT.pay === 'card' ? 'Paid by card' : 'Collect cash'} · ${R0(t.total)}</button>
      <p class="dk-note">${CT.pay === 'upi' ? 'Check the customer’s payment screen shows this amount to your shop before you tap.' : 'GST bill with your GSTIN and drug licence. Stock updates as soon as you tap.'}</p>`;
    const ph = $('#dkph'); let tmo;
    ph.oninput = () => { CT.phone = ph.value; clearTimeout(tmo); const d = ph.value.replace(/\D/g, ''); if (d.length >= 10 && navigator.onLine) tmo = setTimeout(async () => { try { const r = await api('/desk/customer', { method: 'POST', body: { phone: d } }); if (r.app !== CT.app) { CT.app = r.app; drawPay(); const p = $('#dkph'); p.focus(); p.setSelectionRange(p.value.length, p.value.length) } } catch (e) {} }, 350); else if (CT.app && d.length < 10) { CT.app = false; drawPay(); const p = $('#dkph'); p.focus() } };
    const sw = $('#dksend'); if (sw) sw.onclick = () => { CT.send = !CT.send; sw.setAttribute('aria-checked', CT.send) };
    const rx = $('#dkrx'); if (rx) rx.onclick = () => { CT.rx.seen = !CT.rx.seen; rx.setAttribute('aria-checked', CT.rx.seen); rx.innerHTML = CT.rx.seen ? CHECK : '' };
    [['dkrp', 'patient'], ['dkra', 'address'], ['dkrd', 'doctor'], ['dkrg', 'reg']].forEach(([id, k]) => { const i = $('#' + id); if (i) i.oninput = () => { CT.rx[k] = i.value } });
    el.querySelectorAll('[data-d]').forEach(b => b.onclick = () => { CT.disc = +b.dataset.d; drawPay() });
    el.querySelectorAll('[data-pay]').forEach(b => b.onclick = () => { CT.pay = b.dataset.pay; drawPay() });
    $('#dkgo').onclick = collect;
  }
  async function collect() {
    const t = totals(), btn = $('#dkgo');
    if (!CT.cart.length) return;
    if (CT.cart.some(l => l.schedule === 'H' || l.schedule === 'H1') && !CT.rx.seen) { toast('Tick that the pharmacist has seen the prescription.'); return }
    if (CT.cart.some(l => l.schedule === 'H1') && !CT.rx.patient.trim()) { toast('The H1 register needs the patient’s name.'); $('#dkrp').focus(); return }
    const body = { lines: CT.cart.map(l => ({ sku: l.sku, qty: l.qty })), discount: CT.disc, pay: CT.pay, phone: CT.phone, sendToApp: CT.app && CT.send, rx: CT.rx, offlineId: `${devId()}-${Date.now()}` };
    btn.disabled = true; btn.textContent = 'Saving…';
    let bill = null;
    try { const r = await api('/desk/bills', { method: 'POST', body }); bill = r.bill; if (r.sent) toast('Sent to their app') }
    catch (e) {
      if (offline(e)) { body.madeAt = Math.floor(Date.now() / 1000); Q.save(Q.list().concat([body])); for (const l of CT.cart) { const it = CAT.items.find(i => i.sku === l.sku); if (it) it.qty -= l.qty } LS.set('uh-desk-cat-', CAT); bill = { offline: true, no: '—', lines: CT.cart.map(l => ({ name: l.name, qty: l.qty, mrp: l.mrp, gst: l.gst, batches: [] })), mrpTotal: t.mrp, discount: t.disc, tax: t.tax, total: t.total, pay: CT.pay, t: Date.now() / 1000 }; toast('Saved on this device. It will be sent when you’re back online.') }
      else { toast(e.message); btn.disabled = false; drawPay(); return }
    }
    const last = bill, phone = CT.phone;
    Object.assign(CT, { cart: [], disc: 0, phone: '', app: false, send: true, rx: { seen: false, patient: '', doctor: '', reg: '', address: '' } });
    drawCart(); drawPay(); counterTop();
    if (!last.offline) shelf(true).then(drawRes);
    const v = await uhDlg(`Bill ${last.no === '—' ? '(saved offline)' : last.no} · ${R0(last.total)} ${last.pay === 'upi' ? 'by UPI' : last.pay}`, { ok: 'Print bill', no: phone.replace(/\D/g, '').length >= 10 ? 'WhatsApp bill' : 'Done' });
    if (v === true) printBill(last);
    else if (v === false && phone.replace(/\D/g, '').length >= 10) waBill(last, phone);
    const q = $('#dkq'); if (q) q.focus();
  }
  function hold() {
    if (!CT.cart.length) return;
    LS.set('uh-desk-hold-', LS.get('uh-desk-hold-', []).concat([{ cart: CT.cart, phone: CT.phone, t: Date.now() }]).slice(-5));
    Object.assign(CT, { cart: [], phone: '', app: false, disc: 0, rx: { seen: false, patient: '', doctor: '', reg: '', address: '' } });
    drawCart(); drawPay(); counterTop(); toast('Bill held');
  }
  function pickHeld() {
    const held = LS.get('uh-desk-hold-', []);
    const d = sheet(`<h2>Held bills</h2>${held.map((h, i) => `<div style="display:flex;align-items:center;gap:12px;padding:12px 0;border-top:1px solid rgba(0,0,0,.07)"><div style="flex:1;min-width:0"><b>${E(h.cart.map(l => l.name).join(', '))}</b><div class="dk-note">${new Date(h.t).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' })}${h.phone ? ' · ' + E(h.phone) : ''}</div></div><button class="dk-b sm p" data-h="${i}">Open</button></div>`).join('')}<div style="margin-top:12px"><button class="dk-b w" data-x>Close</button></div>`);
    d.querySelector('[data-x]').onclick = () => d.remove();
    d.querySelectorAll('[data-h]').forEach(b => b.onclick = () => { const h = held[+b.dataset.h]; if (CT.cart.length) hold(); CT.cart = h.cart; CT.phone = h.phone || ''; held.splice(+b.dataset.h, 1); LS.set('uh-desk-hold-', held); d.remove(); drawCart(); drawPay(); counterTop() });
  }
  function printBill(b) {
    const s = (CAT && CAT.store) || {}, w = window.open('', '_blank', 'width=420,height=640'); if (!w) { toast('Allow pop-ups to print'); return }
    const rows = b.lines.map(l => `<tr><td>${E(l.name)}<br><small>${(l.batches || []).map(x => `${E(x.batch || '')} ${E(mon(x.exp))}`).join(', ')}</small></td><td>${l.qty}</td><td style="text-align:right">${(l.mrp * l.qty).toFixed(2)}</td></tr>`).join('');
    w.document.write(`<!doctype html><title>Bill ${E(b.no)}</title><style>body{font:13px system-ui;margin:16px;color:#111}h1{font-size:16px;margin:0}table{width:100%;border-collapse:collapse;margin:10px 0}td,th{padding:4px 0;border-bottom:1px dashed #ccc;vertical-align:top}th{text-align:left}small{color:#555}.t{display:flex;justify-content:space-between}</style>
      <h1>${E(s.name || ME.store.name)}</h1><div>${s.gstin ? 'GSTIN ' + E(s.gstin) + ' · ' : ''}${s.licence ? 'DL ' + E(s.licence) : ''}</div><div>Bill ${E(b.no)} · ${new Date((b.t || Date.now() / 1000) * 1000).toLocaleString('en-IN')}</div>
      <table><tr><th>Medicine</th><th>Qty</th><th style="text-align:right">₹</th></tr>${rows}</table>
      <div class="t"><span>MRP total</span><span>${Number(b.mrpTotal).toFixed(2)}</span></div>${b.discount ? `<div class="t"><span>Discount</span><span>− ${Number(b.discount).toFixed(2)}</span></div>` : ''}<div class="t"><span>GST included</span><span>${Number(b.tax).toFixed(2)}</span></div><div class="t"><b>Paid (${E(b.pay)})</b><b>₹${b.total}</b></div>
      <p><small>Thank you. Prices include GST.</small></p><script>print()<\/script>`);
    w.document.close();
  }
  function waBill(b, phone) {
    const d = phone.replace(/\D/g, '').slice(-10), s = ME.store.name;
    const txt = `${s} · bill ${b.no}\n` + b.lines.map(l => `${l.name} × ${l.qty} = ₹${(l.mrp * l.qty).toFixed(2)}`).join('\n') + `\nPaid ₹${b.total} (${b.pay}). GST included ₹${Number(b.tax).toFixed(2)}.`;
    window.open(`https://wa.me/91${d}?text=${encodeURIComponent(txt)}`, '_blank', 'noopener');
  }

  // ----------------------------------------------------------------------------------------- Stock
  const ST = { f: 'attention', q: '', data: null };
  VIEWS.dstock = async () => {
    shell(`${ME.store.name} · stock`, 'Stock', `${own() || ME.user.role === 'pharmacist' ? '<button class="dk-b" id="dkcnt">Count stock</button>' : ''}<button class="dk-b" id="dkprices">App prices</button><button class="dk-b p" id="dkbuy">Add a purchase</button>`,
      `<div class="dk-k" id="dkk">${'<div class="dk-c dk-sk" style="height:128px"></div>'.repeat(own() ? 4 : 3)}</div><div id="dktip"></div>
       <div class="dk-c" style="margin-top:18px;padding:20px 24px;min-height:420px"><div class="dk-chips" id="dkf"></div><div id="dkst"><div class="dk-sk" style="height:300px;margin-top:14px;border-radius:18px"></div></div></div>`);
    $('#dkprices').onclick = () => { view = 'prices'; render() };
    if ($('#dkcnt')) $('#dkcnt').onclick = () => { view = 'dcount'; render() };
    $('#dkbuy').onclick = () => { PU.edit = blankInvoice(); view = 'purchases'; render() };
    try { const [a, b] = await Promise.all([api('/desk/stock'), own() ? api('/branches').catch(() => ({ branches: [] })) : { branches: [] }]); ST.data = a; ST.br = b.branches } catch (e) { $('#dkst').innerHTML = `<div style="padding:30px;color:#646D7E">${E(e.message)}</div>`; return }
    drawStock();
  };
  function drawStock() {
    const d = ST.data, k = d.kpi;
    $('#dkk').innerHTML = `<div class="dk-c"><small>Expiring in 60 days</small><b>${k.expiring}</b><span style="color:${k.expiring ? '#8A4B00' : '#5B6474'};font-weight:600">${k.expiring ? (own() ? R0(k.expiringValue) + ' at cost · ' : '') + 'return or sell first' : 'nothing close to expiry'}</span></div>
      <div class="dk-c"><small>Running low</small><b>${k.low}</b><span>below your reorder level</span></div>
      <div class="dk-c"><small>Out of stock</small><b>${k.out}</b><span style="color:${k.out ? '#B42318' : '#5B6474'};font-weight:${k.out ? 600 : 400}">${k.out ? 'families see another shop' : 'everything on the shelf'}</span></div>
      ${k.value != null ? `<div class="dk-c"><small>Stock value</small><b>${R0(k.value)}</b><span>at purchase price · ${k.count} medicines</span></div>` : ''}`;
    $('#dktip').innerHTML = d.tip ? `<div class="dk-ai" style="margin-top:18px"><i aria-hidden="true">✦</i><div style="flex:1;min-width:240px"><b>${d.tip.n} batch${d.tip.n > 1 ? 'es' : ''} from ${E(d.tip.supplier)} expire soon.</b> Their return window closes in ${d.tip.daysToClose} day${d.tip.daysToClose === 1 ? '' : 's'}, so you get ${R0(d.tip.credit)} credit instead of a loss.</div><button class="dk-b v sm" id="dkret">Make the return list</button><button class="dk-b q sm" id="dknot">Not now</button></div>` : '';
    if (d.tip) { $('#dkret').onclick = () => returnList(d.tip.batches); $('#dknot').onclick = () => { $('#dktip').innerHTML = '' } }
    const att = d.items.filter(x => x.status !== 'ok');
    const F = [['attention', `Needs attention · ${att.length}`], ['expiring', 'Expiring soon'], ['low', 'Running low'], ['out', 'Out of stock'], ['all', 'All medicines']];
    $('#dkf').innerHTML = F.map(([k, n]) => `<button class="dk-chip" aria-pressed="${ST.f === k}" data-f="${k}">${n}</button>`).join('') +
      `<label style="margin-left:auto;display:flex;align-items:center;gap:8px;background:#F1F3F7;border-radius:999px;padding:0 14px;min-height:40px;min-width:min(240px,100%)">${SRCH.replace('20', '17').replace('20', '17')}<input id="dksq" aria-label="Search stock" placeholder="Search stock" value="${E(ST.q)}" style="border:0;background:none;outline:0;font:500 14.5px inherit;font-family:inherit;flex:1;min-width:0;min-height:38px"></label>`;
    $('#dkf').querySelectorAll('[data-f]').forEach(b => b.onclick = () => { ST.f = b.dataset.f; drawStock() });
    const sq = $('#dksq'); sq.oninput = () => { ST.q = sq.value; drawRows() };
    drawRows();
  }
  function drawRows() {
    const d = ST.data, q = ST.q.trim().toLowerCase();
    let rows = d.items.filter(x => ST.f === 'all' ? true : ST.f === 'attention' ? x.status !== 'ok' : ST.f === 'expiring' ? (x.status === 'expiring' || x.status === 'expired') : x.status === ST.f);
    if (q) rows = d.items.filter(x => x.name.toLowerCase().includes(q) || (x.salt || '').toLowerCase().includes(q));
    const el = $('#dkst');
    if (!rows.length) { el.innerHTML = `<div style="padding:60px 10px;text-align:center;color:#646D7E;font-size:15px">${d.items.length ? 'Nothing here. All good.' : 'No stock yet. Add a purchase to fill your shelf.'}</div>`; return }
    const exp = x => { const b = x.batches[0]; if (!b) return '<span style="color:#646D7E">—</span>'; const c = b.days < 0 ? 'r' : b.days <= 90 ? (b.days <= 31 ? 'r' : 'a') : ''; return c ? `<span class="dk-pl ${c}">${E(mon(b.exp))} · ${ago(b.days)}</span>` : E(mon(b.exp)) };
    const inst = x => x.status === 'out' ? '<span class="dk-pl r">Out of stock</span>' : x.status === 'low' ? `<span class="dk-pl a">${x.qty} left · reorder at ${x.reorder}</span>` : `${x.qty} ${x.batches.length > 1 ? `· ${x.batches.length} batches` : ''}`;
    const step = x => !x.step ? '<span style="color:#116634;font-weight:600;font-size:14px">All good</span>' : `<button class="dk-b sm ${x.step.kind === 'reorder' ? 'p' : ''}" data-s="${E(x.sku)}">${E(x.step.label)}</button>`;
    el.innerHTML = `<div class="dk-tw"><table class="dk-t" style="min-width:860px"><thead><tr><th>Medicine</th><th>Batch</th><th>Expiry</th><th>In stock</th><th>Supplier</th><th class="r">Next step</th></tr></thead><tbody>${rows.slice(0, 200).map(x => `<tr>
      <td><button data-lv="${E(x.sku)}" aria-label="${E(x.name)}: reorder level${(ST.br || []).length > 1 ? ' and move to a branch' : ''}" style="all:unset;cursor:pointer;display:inline-flex;align-items:center;gap:6px"><b>${E(x.name)}</b><span aria-hidden="true" style="color:#1D5BD8;font-weight:700">›</span></button><small>${E([x.salt, x.form].filter(Boolean).join(' · '))}</small></td>
      <td>${E(x.batches.map(b => b.batch).filter(Boolean).join(' · ') || (x.noBatch ? 'No batch details' : '—'))}</td><td>${exp(x)}</td><td>${inst(x)}</td><td style="color:#5B6474">${E(x.supplier || '—')}</td><td class="r">${step(x)}</td></tr>`).join('')}</tbody></table></div>`;
    el.querySelectorAll('[data-s]').forEach(b => b.onclick = () => { const x = d.items.find(i => i.sku === b.dataset.s); if (x.step.kind === 'return') returnList([x.step.batch]); else if (x.step.kind === 'reorder') toOrder(x, x.step.qty); else toast('Sell this batch first at the counter.') });
    el.querySelectorAll('[data-lv]').forEach(b => b.onclick = () => setLevel(d.items.find(i => i.sku === b.dataset.lv)));
  }
  function setLevel(x) {
    const br = (ST.br || []).filter(b => !b.here);
    const d = sheet(`<h2>${E(x.name)}</h2><label class="dk-lb" for="dklv">Reorder when stock falls to</label><input class="dk-in" id="dklv" inputmode="numeric" value="${x.reorder || ''}" placeholder="e.g. 30"><p class="dk-note" style="margin-top:8px">Sells about ${x.perDay} a day over the last 30 days.</p><div style="display:flex;gap:10px;margin-top:16px"><button class="dk-b w" data-x>Cancel</button><button class="dk-b p w" data-ok>Save</button></div>
      ${br.length && x.qty > 0 ? `<div style="height:1px;background:rgba(0,0,0,.08);margin:22px 0 18px"></div><b style="font-size:17px">Move to another branch</b><p class="dk-note" style="margin:4px 0 12px">Oldest expiry goes first. Batch and expiry move with the strips.</p>
      <label class="dk-lb" for="dkmto">To</label><select class="dk-in" id="dkmto">${br.map(b => `<option value="${E(b.id)}">${E(b.name)}${b.area && !b.name.toLowerCase().includes(b.area.toLowerCase()) ? ' · ' + E(b.area) : ''}</option>`).join('')}</select>
      <label class="dk-lb" for="dkmq" style="margin-top:12px">How many (${x.qty} here)</label><input class="dk-in" id="dkmq" inputmode="numeric" placeholder="e.g. 10">
      <button class="dk-b w" id="dkmv" style="margin-top:14px">Move</button>` : ''}`);
    const mv = d.querySelector('#dkmv');
    if (mv) mv.onclick = async () => { const q = parseInt($('#dkmq').value || '0', 10), to = $('#dkmto'); if (!(q > 0) || q > x.qty) return toast(`Enter 1 to ${x.qty}.`); if (!await uhConfirm(`Move ${q} of ${x.name} to ${to.options[to.selectedIndex].text}?`)) return; mv.disabled = true; try { const r = await api('/desk/transfer', { method: 'POST', body: { to: to.value, sku: x.sku, qty: q } }); toast(`Moved ${r.moved} to ${r.to}`); d.remove(); ST.data = await api('/desk/stock'); drawStock() } catch (e) { toast(e.message); mv.disabled = false } };
    d.querySelector('[data-x]').onclick = () => d.remove();
    d.querySelector('[data-ok]').onclick = async () => { const v = parseInt($('#dklv').value || '0', 10); try { await api(`/desk/stock/${encodeURIComponent(x.sku)}/level`, { method: 'PUT', body: { reorder: isNaN(v) ? 0 : v } }); d.remove(); ST.data = await api('/desk/stock'); drawStock() } catch (e) { toast(e.message) } };
  }
  async function returnList(ids) {
    const all = ST.data.items.flatMap(x => x.batches.map(b => ({ ...b, name: x.name, supplier: x.supplier }))), list = all.filter(b => ids.includes(b.id));
    const d = sheet(`<h2>Return to ${E(list[0] ? list[0].supplier || 'supplier' : 'supplier')}</h2><div>${list.map(b => `<div style="display:flex;justify-content:space-between;gap:10px;padding:10px 0;border-top:1px solid rgba(0,0,0,.07)"><span><b>${E(b.name)}</b><br><small style="color:#646D7E">Batch ${E(b.batch)} · Exp ${E(mon(b.exp))}</small></span><span>${b.qty} strips</span></div>`).join('')}</div><p class="dk-note" style="margin:10px 0 0">These come off your shelf now. Hand them over with the printed list.</p><div style="display:flex;gap:10px;margin-top:16px"><button class="dk-b w" data-x>Cancel</button><button class="dk-b p w" data-ok>Take off shelf and print</button></div>`);
    d.querySelector('[data-x]').onclick = () => d.remove();
    d.querySelector('[data-ok]').onclick = async () => {
      try { const r = await api('/desk/returns', { method: 'POST', body: { batches: ids } }); d.remove(); toast(`Credit due ${R0(r.credit)}`);
        const w = window.open('', '_blank', 'width=520,height=640'); if (w) { w.document.write(`<!doctype html><title>Return list</title><style>body{font:13px system-ui;margin:20px}td,th{padding:6px;border-bottom:1px solid #ddd;text-align:left}</style><h2>${E(ME.store.name)} · return list</h2><p>${new Date().toLocaleDateString('en-IN')}</p><table><tr><th>Medicine</th><th>Batch</th><th>Expiry</th><th>Qty</th><th>Value ₹</th></tr>${r.lines.map(l => `<tr><td>${E(l.name)}</td><td>${E(l.batch)}</td><td>${E(mon(l.exp))}</td><td>${l.qty}</td><td>${l.value.toFixed(2)}</td></tr>`).join('')}</table><p><b>Credit due ₹${r.credit.toFixed(2)}</b></p><script>print()<\/script>`); w.document.close() }
        ST.data = await api('/desk/stock'); drawStock(); shelf(true) } catch (e) { toast(e.message) }
    };
  }
  function toOrder(x, qty) {
    const l = LS.get('uh-desk-po-', []).filter(o => o.sku !== x.sku).concat([{ sku: x.sku, name: x.name, qty, supplier: x.supplier }]);
    LS.set('uh-desk-po-', l); toast(`${x.name} × ${qty} added to your order list`);
  }

  // ----------------------------------------------------------------------------------------- Purchases
  const PU = { edit: null, photo: '' };
  const blankInvoice = () => ({ supplier: '', supplierGstin: '', invoiceNo: '', date: new Date().toISOString().slice(0, 10), dueDays: 30, returnDays: 0, lines: [{ name: '', batch: '', exp: '', qty: 0, free: 0, rate: 0, mrp: 0, gst: 5, check: '' }] });
  VIEWS.purchases = async () => {
    if (PU.edit) return invoiceEditor();
    shell(`${ME.store.name} · suppliers`, 'Purchases', `<label class="dk-b" style="cursor:pointer">Read an invoice photo<input type="file" accept="image/*,application/pdf" capture="environment" id="dkpf" style="display:none"></label><button class="dk-b p" id="dknew">Type an invoice</button>`,
      `<div class="dk-row"><section class="dk-main"><div class="dk-c" style="padding:20px 24px;min-height:300px"><h2 style="margin:0;font-size:19px">Recent invoices</h2><div id="dkpl"><div class="dk-sk" style="height:220px;margin-top:14px;border-radius:18px"></div></div></div></section>
       <div class="dk-side" style="display:flex;flex-direction:column;gap:16px"><div class="dk-c" style="padding:22px;min-height:150px" id="dkpo"></div>${own() ? '<div class="dk-c" style="padding:22px;min-height:150px" id="dkow"></div>' : ''}</div></div>`);
    $('#dknew').onclick = () => { PU.edit = blankInvoice(); PU.photo = ''; invoiceEditor() };
    $('#dkpf').onchange = e => readPhoto(e.target.files[0]);
    drawPO();
    let r; try { r = await api('/desk/purchases') } catch (e) { $('#dkpl').innerHTML = `<p style="color:#646D7E">${E(e.message)}</p>`; return }
    $('#dkpl').innerHTML = r.purchases.length ? `<div class="dk-tw"><table class="dk-t" style="min-width:640px"><thead><tr><th>Date</th><th>Supplier</th><th>Invoice</th><th>Strips</th><th class="r">Total</th><th class="r"></th></tr></thead><tbody>${r.purchases.map(p => `<tr><td>${E(new Date(p.date).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }))}</td><td><b>${E(p.supplier)}</b></td><td>${E(p.invoiceNo || '—')}</td><td>${p.strips}</td><td class="r"><b>${R0(p.total)}</b>${p.owed && own() ? `<small>${R0(p.owed)} to pay · by ${E(new Date(p.due).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }))}</small>` : ''}</td><td class="r">${p.status === 'draft' ? `<button class="dk-b sm" data-open="${p.id}">Finish</button>` : '<span class="dk-pl g">Added</span>'}</td></tr>`).join('')}</tbody></table></div>`
      : `<div style="padding:60px 10px;text-align:center;color:#646D7E;font-size:15px">No invoices yet. Photograph your next supplier invoice and the lines fill in for you to check.</div>`;
    $('#dkpl').querySelectorAll('[data-open]').forEach(b => b.onclick = () => { const p = r.purchases.find(x => x.id === b.dataset.open); PU.edit = { id: p.id, supplier: p.supplier, invoiceNo: p.invoiceNo, date: p.date, dueDays: 30, returnDays: 0, supplierGstin: '', lines: p.lines.map(l => ({ ...l })) }; invoiceEditor() });
    if ($('#dkow')) $('#dkow').innerHTML = `<h2 style="margin:0 0 12px;font-size:19px">Owed to suppliers</h2>${r.owed.length ? r.owed.map(o => `<div style="display:flex;justify-content:space-between;gap:10px;padding:10px 0;border-top:1px solid rgba(0,0,0,.07)"><span><b>${E(o.supplier)}</b><br><small style="color:#646D7E">next by ${E(new Date(o.nextDue).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }))}</small></span><b>${R0(o.owed)}</b></div>`).join('') : '<p class="dk-note" style="font-size:14px">Nothing owed.</p>'}`;
  };
  function drawPO() {
    const l = LS.get('uh-desk-po-', []), el = $('#dkpo'); if (!el) return;
    el.innerHTML = `<h2 style="margin:0 0 12px;font-size:19px">To order</h2>${l.length ? l.map((o, i) => `<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 0;border-top:1px solid rgba(0,0,0,.07)"><span><b>${E(o.name)}</b><br><small style="color:#646D7E">${E(o.supplier || 'Any supplier')}</small></span><span style="display:flex;gap:8px;align-items:center"><b>${o.qty}</b><button class="dk-b q sm" data-rm="${i}" aria-label="Remove ${E(o.name)}">×</button></span></div>`).join('') + `<button class="dk-b p w" id="dkposend" style="margin-top:12px">Send order on WhatsApp</button>` : '<p class="dk-note" style="font-size:14px">Tap Reorder on the Stock page to build an order.</p>'}`;
    el.querySelectorAll('[data-rm]').forEach(b => b.onclick = () => { l.splice(+b.dataset.rm, 1); LS.set('uh-desk-po-', l); drawPO() });
    const s = $('#dkposend'); if (s) s.onclick = () => { const txt = `Order from ${ME.store.name}\n` + l.map(o => `${o.name} × ${o.qty}`).join('\n'); window.open('https://wa.me/?text=' + encodeURIComponent(txt), '_blank', 'noopener') };
  }
  async function readPhoto(f) {
    if (!f) return;
    PU.photo = URL.createObjectURL(f);
    PU.edit = blankInvoice(); PU.edit.reading = true; invoiceEditor();
    const fd = new FormData(); fd.append('file', f);
    try {
      const r = await fetch('/api/partner/desk/purchases/read', { method: 'POST', body: fd, credentials: 'same-origin' });
      const j = await r.json(); if (!r.ok) throw new Error(j.detail || 'Couldn’t read this photo');
      PU.edit = { ...blankInvoice(), ...j, lines: j.lines.length ? j.lines : blankInvoice().lines }; PU.edit.read = j;
    } catch (e) { PU.edit.reading = false; toast(e.message) }
    invoiceEditor();
  }
  function invTotals(p) { let t = 0, g = 0, s = 0; for (const l of p.lines) { const a = (+l.qty || 0) * (+l.rate || 0); t += a; g += a * (+l.gst || 0) / 100; s += (+l.qty || 0) + (+l.free || 0) } return { taxable: t, tax: g, total: Math.round(t + g), strips: s } }
  function invoiceEditor() {
    const p = PU.edit, t = invTotals(p), checks = p.lines.filter(l => l.check).length;
    shell(`New purchase${p.supplier ? ' · ' + p.supplier : ''}`, p.invoiceNo ? `Invoice ${p.invoiceNo}` : 'New invoice',
      p.reading ? '<span class="dk-pl n">Reading the photo…</span>' : (p.read ? `<span class="dk-pl g">Read from the photo · ${p.lines.length} lines</span>` : '') + (checks ? `<span class="dk-pl a">${checks} line${checks > 1 ? 's' : ''} to check</span>` : ''),
      `<div class="dk-row"><div class="dk-c dk-side" style="flex:1 1 320px;padding:18px;display:flex;flex-direction:column;gap:14px">
        ${PU.photo ? `<div class="dk-ph"><img src="${PU.photo}" alt="Supplier invoice photo"></div>` : ''}
        <div><label class="dk-lb" for="dksup">Supplier</label><input class="dk-in" id="dksup" value="${E(p.supplier)}" placeholder="e.g. Lakshmi Distributors"></div>
        <div class="dk-grid2" style="grid-template-columns:repeat(auto-fit,minmax(130px,1fr))"><div><label class="dk-lb" for="dkinv">Invoice no.</label><input class="dk-in" id="dkinv" value="${E(p.invoiceNo)}"></div><div><label class="dk-lb" for="dkdt">Invoice date</label><input class="dk-in" id="dkdt" type="date" value="${E(p.date)}"></div>
        <div><label class="dk-lb" for="dkdd">Pay within (days)</label><input class="dk-in" id="dkdd" inputmode="numeric" value="${p.dueDays}"></div><div><label class="dk-lb" for="dkrd2">Takes returns (days before expiry)</label><input class="dk-in" id="dkrd2" inputmode="numeric" value="${p.returnDays || ''}" placeholder="e.g. 30"></div></div>
        <div><label class="dk-lb" for="dkgs">Supplier GSTIN</label><input class="dk-in" id="dkgs" value="${E(p.supplierGstin || '')}"></div>
        <button class="dk-b w" id="dkback">Back to purchases</button></div>
       <section class="dk-c dk-main" style="padding:22px 24px;min-height:420px">${p.reading ? '<div class="dk-sk" style="height:360px;border-radius:18px"></div>' : `
        <div class="dk-tw dk-ed"><table class="dk-t" style="min-width:860px"><thead><tr><th>Medicine</th><th>Batch</th><th>Expiry</th><th>Qty</th><th>Free</th><th>Rate</th><th>MRP</th><th>GST %</th><th class="r">Amount</th><th></th></tr></thead><tbody>
        ${p.lines.map((l, i) => `<tr class="${l.check ? 'ck' : ''}"><td style="min-width:180px"><input data-i="${i}" data-k="name" value="${E(l.name)}" aria-label="Medicine">${l.check ? `<small style="color:#8A4B00;font-weight:600">Please check the ${E(l.check === 'exp' ? 'expiry' : l.check)}</small>` : ''}</td>
          <td><input data-i="${i}" data-k="batch" value="${E(l.batch)}" aria-label="Batch" class="${l.check === 'batch' ? 'ck' : ''}" style="width:96px"></td><td><input data-i="${i}" data-k="exp" value="${E(l.exp)}" placeholder="MM/YYYY" aria-label="Expiry" class="${l.check === 'exp' ? 'ck' : ''}" style="width:96px"></td>
          <td><input data-i="${i}" data-k="qty" value="${l.qty || ''}" inputmode="numeric" aria-label="Quantity" class="${l.check === 'qty' ? 'ck' : ''}" style="width:64px"></td><td><input data-i="${i}" data-k="free" value="${l.free || ''}" inputmode="numeric" aria-label="Free" style="width:56px"></td>
          <td><input data-i="${i}" data-k="rate" value="${l.rate || ''}" inputmode="decimal" aria-label="Rate" class="${l.check === 'rate' ? 'ck' : ''}" style="width:80px"></td><td><input data-i="${i}" data-k="mrp" value="${l.mrp || ''}" inputmode="decimal" aria-label="MRP" class="${l.check === 'mrp' ? 'ck' : ''}" style="width:80px"></td>
          <td><input data-i="${i}" data-k="gst" value="${l.gst}" inputmode="decimal" aria-label="GST" style="width:56px"></td><td class="r" data-amt="${i}" style="font-weight:700;white-space:nowrap">${R((+l.qty || 0) * (+l.rate || 0))}</td><td><button class="dk-b q sm" data-del="${i}" aria-label="Remove line">×</button></td></tr>`).join('')}</tbody></table></div>
        <button class="dk-b sm" id="dkadd" style="margin-top:12px">Add a line</button>
        <div style="display:flex;flex-wrap:wrap;gap:20px;justify-content:space-between;align-items:flex-end;border-top:1px solid rgba(0,0,0,.07);margin-top:14px;padding-top:16px">
          <div style="font-size:14.5px;color:#5B6474;line-height:1.6" id="dktx">Taxable ${R(t.taxable)} · GST ${R(t.tax)}${p.read && p.read.printedTotal ? `<br>${p.read.matches ? 'Matches the invoice total.' : `The invoice says ${R(p.read.printedTotal)}. Please check the lines.`}` : ''}</div>
          <div style="text-align:right"><div style="font-size:14px;color:#5B6474;font-weight:600">Invoice total</div><div style="font-size:34px;font-weight:800;letter-spacing:-.02em" id="dktt">${R0(t.total)}</div></div></div>
        <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:16px;justify-content:flex-end"><button class="dk-b" id="dkdraft">Save as draft</button><button class="dk-b p" id="dkstock">Add ${t.strips} strips to stock</button></div>`}</section></div>`);
    $('#dkback').onclick = () => { PU.edit = null; VIEWS.purchases() };
    [['dksup', 'supplier'], ['dkinv', 'invoiceNo'], ['dkdt', 'date'], ['dkdd', 'dueDays'], ['dkrd2', 'returnDays'], ['dkgs', 'supplierGstin']].forEach(([id, k]) => { const i = $('#' + id); i.oninput = () => { p[k] = /Days$/.test(k) ? (parseInt(i.value, 10) || 0) : i.value } });
    if (p.reading) return;
    document.querySelectorAll('.dk-ed input[data-i]').forEach(inp => inp.oninput = () => {
      const l = p.lines[+inp.dataset.i], k = inp.dataset.k; l[k] = ['qty', 'free'].includes(k) ? (parseInt(inp.value, 10) || 0) : ['rate', 'mrp', 'gst'].includes(k) ? (parseFloat(inp.value) || 0) : inp.value;
      if (l.check && (k === l.check || (k === 'exp' && l.check === 'exp'))) { l.check = ''; inp.classList.remove('ck'); inp.closest('tr').classList.remove('ck') }
      const tt = invTotals(p); $(`[data-amt="${inp.dataset.i}"]`).textContent = R((+l.qty || 0) * (+l.rate || 0)); $('#dktt').textContent = R0(tt.total); $('#dkstock').textContent = `Add ${tt.strips} strips to stock`;
    });
    document.querySelectorAll('[data-del]').forEach(b => b.onclick = () => { p.lines.splice(+b.dataset.del, 1); if (!p.lines.length) p.lines = blankInvoice().lines; invoiceEditor() });
    $('#dkadd').onclick = () => { p.lines.push(blankInvoice().lines[0]); invoiceEditor() };
    const save = async add => { try { const body = { supplier: p.supplier, supplierGstin: p.supplierGstin || '', invoiceNo: p.invoiceNo, date: p.date, dueDays: p.dueDays || 0, returnDays: p.returnDays || 0, lines: p.lines.map(l => ({ ...l, qty: +l.qty || 0, free: +l.free || 0, rate: +l.rate || 0, mrp: +l.mrp || 0, gst: +l.gst || 0 })), add };
        if (p.id) body.id = p.id; await api('/desk/purchases', { method: 'POST', body });
        toast(add ? 'Added to stock' : 'Saved as draft'); PU.edit = null; PU.photo = ''; shelf(true); VIEWS.purchases() } catch (e) { toast(e.message) } };
    $('#dkdraft').onclick = () => save(false); $('#dkstock').onclick = () => save(true);
  }

  // ----------------------------------------------------------------------------------------- Count stock
  const CNT = { q: '', res: null };
  VIEWS.dcount = async () => {
    const draft = LS.get('uh-count-', {});
    shell(`${ME.store.name} · shelf count`, 'Count stock', `<button class="dk-b" id="dkcb">Back to stock</button><button class="dk-b p" id="dkcs">Save count</button>`, `<div id="dkct"><div class="dk-c dk-sk" style="height:420px"></div></div>`);
    $('#dkcb').onclick = () => { CNT.res = null; view = 'dstock'; render() };
    let d; try { d = await api('/desk/stock') } catch (e) { $('#dkct').innerHTML = `<div class="dk-c" style="padding:30px;color:#646D7E">${E(e.message)}</div>`; return }
    if (view !== 'dcount') return;
    const items = d.items.filter(x => x.batches && x.batches.length || x.qty > 0).sort((a, b) => a.name.localeCompare(b.name));
    const el = $('#dkct');
    if (CNT.res) {
      const r = CNT.res;
      $('#dkcs').hidden = true;
      el.innerHTML = `<div class="dk-k"><div class="dk-c"><small>Counted</small><b>${r.counted}</b><span>medicines</span></div><div class="dk-c"><small>Differences</small><b>${r.lines.length}</b><span>${r.lines.length ? 'stock corrected to the shelf' : 'shelf matches the system'}</span></div><div class="dk-c"><small>Short</small><b>₹${Math.round(r.short).toLocaleString('en-IN')}</b><span>at cost</span></div><div class="dk-c"><small>Extra</small><b>₹${Math.round(r.extra).toLocaleString('en-IN')}</b><span>at cost</span></div></div>
        ${r.lines.length ? `<div class="dk-c" style="padding:20px 24px;margin-top:18px"><b style="font-size:20px">What changed</b><div class="dk-tw" style="margin-top:8px"><table class="dk-t"><thead><tr><th>Medicine</th><th>System</th><th>Shelf</th><th>Difference</th><th>At cost</th></tr></thead><tbody>${r.lines.map(x => `<tr><td><b>${E(x.name)}</b></td><td>${x.system}</td><td>${x.counted}</td><td><span class="dk-pl ${x.diff < 0 ? 'r' : 't'}">${x.diff > 0 ? '+' : ''}${x.diff}</span></td><td>₹${Math.round(x.value).toLocaleString('en-IN')}</td></tr>`).join('')}</tbody></table></div><p class="dk-note" style="margin:12px 0 0">Shortfalls came off the oldest-expiry batches; extra strips went onto the newest. Each line is in Activity.</p></div>` : ''}`;
      return;
    }
    const n = Object.keys(draft).length;
    el.innerHTML = `<div class="dk-c" style="padding:20px 24px"><div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center"><label class="dk-in" style="display:flex;align-items:center;gap:8px;flex:1 1 240px;min-height:44px">${SRCH}<input id="dkcq" placeholder="Find a medicine" value="${E(CNT.q)}" style="border:0;background:none;outline:0;font:inherit;flex:1;min-width:0" aria-label="Find a medicine"></label><span class="dk-note" id="dkcn" style="margin:0">${n} of ${items.length} counted · saved on this device as you type</span></div>
      <div id="dkcl" style="margin-top:6px"></div></div>`;
    const draw = () => {
      const q = CNT.q.toLowerCase(), rows = items.filter(x => !q || x.name.toLowerCase().includes(q) || (x.salt || '').toLowerCase().includes(q));
      $('#dkcl').innerHTML = rows.length ? rows.map(x => { const v = draft[x.sku], df = v == null ? null : v - x.qty; return `<div style="display:flex;gap:10px;align-items:center;padding:12px 0;border-top:1px solid rgba(0,0,0,.07)"><div style="flex:1 1 0;min-width:0"><b>${E(x.name)}</b><small style="display:block;color:#646D7E;font-size:13px">${E(x.salt || '')}${x.salt ? ' · ' : ''}system ${x.qty}</small></div><span class="dk-pl ${df == null ? 'n' : df < 0 ? 'r' : df > 0 ? 't' : 'g'}" style="min-width:56px;text-align:center;flex:none;${df == null ? 'visibility:hidden' : ''}">${df == null ? '·' : df === 0 ? 'Matches' : (df > 0 ? '+' : '') + df}</span><input class="dk-in" data-ct="${E(x.sku)}" inputmode="numeric" placeholder="Count" value="${v == null ? '' : v}" aria-label="${E(x.name)} on shelf" style="width:clamp(84px,22vw,120px);flex:none"></div>` }).join('') : '<p style="padding:20px 0 4px;color:#646D7E;margin:0">No medicine by that name.</p>';
      $('#dkcl').querySelectorAll('[data-ct]').forEach(i => i.oninput = () => { const v = i.value.trim(); if (v === '') delete draft[i.dataset.ct]; else if (/^\d+$/.test(v)) draft[i.dataset.ct] = +v; LS.set('uh-count-', draft); const x = items.find(y => y.sku === i.dataset.ct), pl = i.previousElementSibling, df = draft[x.sku] == null ? null : draft[x.sku] - x.qty; pl.style.visibility = df == null ? 'hidden' : ''; pl.className = 'dk-pl ' + (df == null ? 'n' : df < 0 ? 'r' : df > 0 ? 't' : 'g'); pl.textContent = df == null ? '·' : df === 0 ? 'Matches' : (df > 0 ? '+' : '') + df; $('#dkcn').textContent = `${Object.keys(draft).length} of ${items.length} counted · saved on this device as you type` });
    };
    draw();
    $('#dkcq').oninput = e => { CNT.q = e.target.value; draw() };
    $('#dkcs').onclick = async () => {
      const lines = Object.entries(draft).map(([sku, counted]) => ({ sku, counted }));
      if (!lines.length) return toast('Type what’s on the shelf for at least one medicine.');
      const diffs = lines.filter(l => { const x = items.find(y => y.sku === l.sku); return x && x.qty !== l.counted }).length;
      if (!await uhConfirm(`Save ${lines.length} counted? ${diffs ? diffs + ' will be corrected to the shelf.' : 'All match the system.'}`)) return;
      $('#dkcs').disabled = true;
      try { CNT.res = await api('/desk/count', { method: 'POST', body: { lines } }); LS.set('uh-count-', {}); VIEWS.dcount() } catch (e) { toast(e.message); $('#dkcs').disabled = false }
    };
  };
  // ----------------------------------------------------------------------------------------- Activity (who did what)
  const AC = { day: new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10), kind: '', who: '' };
  const ACK = [['', 'All'], ['bill', 'Bills'], ['discount', 'Discounts'], ['cancel', 'Cancels'], ['stock', 'Stock'], ['purchase', 'Purchases'], ['order', 'App orders'], ['lab', 'Lab'], ['clinic', 'Clinic'], ['team', 'Team']];
  async function actPane(el) {
    const kinds = ACK.filter(([k]) => !k || ({ pharmacy: ['bill', 'discount', 'cancel', 'stock', 'purchase', 'order', 'team'], lab: ['order', 'lab', 'team'], hospital: ['clinic', 'team'] }[ME.store.kind] || []).includes(k));
    const r = await api(`/activity?day=${AC.day}&kind=${AC.kind}&who=${encodeURIComponent(AC.who)}`);
    const tm = t => new Date(t * 1000).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' });
    el.innerHTML = `<div class="dk-c" style="padding:20px 24px"><div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center"><div class="dk-chips" role="group" aria-label="What">${kinds.map(([k, n]) => `<button class="dk-chip" aria-pressed="${AC.kind === k}" data-ak="${k}">${n}</button>`).join('')}</div><span style="flex:1"></span><select class="dk-in" id="dkaw" aria-label="Who" style="width:auto;min-height:40px"><option value="">Everyone</option>${r.people.map(p => `<option value="${E(p.id)}" ${AC.who === p.id ? 'selected' : ''}>${E(p.name)}</option>`).join('')}</select></div>
      ${r.events.length ? `<div style="margin-top:8px">${r.events.map(e => `<div style="display:flex;gap:14px;align-items:flex-start;padding:12px 0;border-top:1px solid rgba(0,0,0,.07)"><span style="flex:0 0 72px;color:#646D7E;font-size:14px;font-variant-numeric:tabular-nums">${tm(e.t)}</span><div style="flex:1;min-width:0"><b style="font-weight:600">${E(e.text)}</b><span style="display:block;font-size:13px;color:#646D7E">${E(e.who)}</span></div>${e.amount ? `<span style="font-weight:600;white-space:nowrap">₹${Math.round(e.amount).toLocaleString('en-IN')}</span>` : ''}</div>`).join('')}</div>`
        : `<div style="padding:28px 6px 10px;color:#646D7E;text-align:center">Nothing ${AC.kind ? 'of this kind ' : ''}on this day${AC.who ? ' by this person' : ''}.</div>`}
      <p class="dk-note" style="margin:14px 0 0">Every line is written when it happens and can’t be edited or deleted.</p></div>`;
    el.querySelectorAll('[data-ak]').forEach(b => b.onclick = () => { AC.kind = b.dataset.ak; actPane(el) });
    $('#dkaw').onchange = e => { AC.who = e.target.value; actPane(el) };
  }
  VIEWS.activity = async () => {
    shell(`Who did what · ${ME.store.name}`, 'Activity', `<input type="date" class="dk-in" id="dkad" value="${AC.day}" aria-label="Day" style="width:auto;min-height:44px">`, `<div id="dkrc"><div class="dk-c dk-sk" style="height:420px"></div></div>`);
    $('#dkad').onchange = e => { AC.day = e.target.value; VIEWS.activity() };
    try { await actPane($('#dkrc')) } catch (e) { $('#dkrc').innerHTML = `<div class="dk-c" style="padding:30px;color:#646D7E">${E(e.message)}</div>` }
  };
  // ----------------------------------------------------------------------------------------- Records
  const RC = { tab: 'h1', month: new Date().toISOString().slice(0, 7) };
  VIEWS.records = async () => {
    const tabs = [['h1', 'H1 register']].concat(own() ? [['gst', 'GST'], ['act', 'Activity']] : []);
    shell(`Registers and tax · ${ME.store.name}`, 'Records', `${RC.tab === 'act' ? `<input type="date" class="dk-in" id="dkad" value="${AC.day}" aria-label="Day" style="width:auto;min-height:44px">` : `<input type="month" class="dk-in" id="dkmo" value="${RC.month}" aria-label="Month" style="width:auto;min-height:44px">`}<div class="dk-seg" role="tablist" aria-label="Records">${tabs.map(([k, n]) => `<button role="tab" aria-selected="${RC.tab === k}" data-t="${k}">${n}</button>`).join('')}</div>`,
      `<div id="dkrc"><div class="dk-c dk-sk" style="height:420px"></div></div>`);
    document.querySelectorAll('[data-t]').forEach(b => b.onclick = () => { RC.tab = b.dataset.t; VIEWS.records() });
    if ($('#dkmo')) $('#dkmo').onchange = e => { RC.month = e.target.value; VIEWS.records() };
    if ($('#dkad')) $('#dkad').onchange = e => { AC.day = e.target.value; VIEWS.records() };
    try { RC.tab === 'act' ? await actPane($('#dkrc')) : RC.tab === 'gst' ? await gstPane() : await h1Pane() } catch (e) { $('#dkrc').innerHTML = `<div class="dk-c" style="padding:30px;color:#646D7E">${E(e.message)}</div>` }
  };
  async function h1Pane() {
    const r = await api('/desk/h1?month=' + RC.month);
    $('#dkrc').innerHTML = `<div class="dk-c" style="padding:20px 24px;min-height:420px"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"><div><h2 style="margin:0;font-size:19px">Schedule H1 register · ${E(new Date(RC.month + '-01').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' }))}</h2><div style="font-size:13.5px;color:#5B6474;margin-top:2px">Filled in from each bill. ${r.gaps ? `<b style="color:#8A4B00">${r.gaps} entr${r.gaps > 1 ? 'ies need' : 'y needs'} details.</b>` : 'Nothing to write by hand.'}</div></div><button class="dk-b sm" id="dkh1p" ${r.entries.length ? '' : 'disabled'}>Print for the inspector</button></div>
      ${r.entries.length ? `<div class="dk-tw"><table class="dk-t" style="min-width:820px"><thead><tr><th>Date · bill</th><th>Medicine · qty</th><th>Patient</th><th>Doctor</th><th>Prescription</th><th class="r"></th></tr></thead><tbody>${r.entries.map(x => `<tr style="${x.missing.length && !x.cancelled ? 'background:#FFF4E0' : ''}"><td><b>${E(new Date(x.t * 1000).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }))}</b><small>${x.app ? 'App order' : 'Bill ' + x.no}${x.cancelled ? ' · cancelled' : ''}</small></td><td><b>${E(x.name)}</b><small>${x.qty} · ${E(x.batches || '—')}</small></td><td>${E(x.patient || '—')}<small>${E(x.address || '')}</small></td><td>${x.doctor ? E(x.doctor) + `<small>${x.reg ? 'Reg. ' + E(x.reg) : ''}</small>` : '<span style="color:#8A4B00;font-weight:600">Doctor’s name missing</span>'}</td><td>${x.rxKind ? `<span class="dk-pl ${x.rxKind.startsWith('Digital') ? 'g' : 'n'}">${E(x.rxKind)}</span>` : '—'}</td><td class="r">${x.missing.length && !x.cancelled && !x.app ? `<button class="dk-b sm" style="background:#8A4B00;color:#fff" data-fix="${x.bill}">Complete entry</button>` : ''}</td></tr>`).join('')}</tbody></table></div>`
        : `<div style="padding:60px 10px;text-align:center;color:#646D7E;font-size:15px">No Schedule H1 medicines sold this month.</div>`}
      <p class="dk-note" style="margin-top:12px">Kept for as long as the law asks, and never deleted when a bill is cancelled.</p></div>`;
    const pb = $('#dkh1p'); if (pb) pb.onclick = () => { const w = window.open('', '_blank'); if (!w) return; w.document.write(`<!doctype html><title>H1 register</title><style>body{font:12px system-ui;margin:20px}td,th{padding:6px;border:1px solid #ccc;text-align:left;vertical-align:top}table{border-collapse:collapse;width:100%}</style><h2>${E(ME.store.name)} · Schedule H1 register · ${E(RC.month)}</h2><table><tr><th>Date</th><th>Bill</th><th>Medicine</th><th>Qty</th><th>Batch</th><th>Patient &amp; address</th><th>Prescriber &amp; reg. no.</th><th>Prescription</th></tr>${r.entries.map(x => `<tr><td>${new Date(x.t * 1000).toLocaleDateString('en-IN')}</td><td>${x.no}${x.cancelled ? ' (cancelled)' : ''}</td><td>${E(x.name)}</td><td>${x.qty}</td><td>${E(x.batches)}</td><td>${E(x.patient)}<br>${E(x.address)}</td><td>${E(x.doctor)}<br>${E(x.reg)}</td><td>${E(x.rxKind || '')}</td></tr>`).join('')}</table><script>print()<\/script>`); w.document.close() };
    document.querySelectorAll('[data-fix]').forEach(b => b.onclick = () => {
      const x = r.entries.find(e => e.bill === b.dataset.fix);
      const d = sheet(`<h2>Complete bill ${x.no}</h2><div style="display:flex;flex-direction:column;gap:12px"><div><label class="dk-lb" for="fxp">Patient</label><input class="dk-in" id="fxp" value="${E(x.patient)}"></div><div><label class="dk-lb" for="fxa">Patient’s address</label><input class="dk-in" id="fxa" value="${E(x.address)}"></div><div class="dk-grid2"><div><label class="dk-lb" for="fxd">Doctor</label><input class="dk-in" id="fxd" value="${E(x.doctor)}"></div><div><label class="dk-lb" for="fxr">Reg. no.</label><input class="dk-in" id="fxr" value="${E(x.reg)}"></div></div></div><div style="display:flex;gap:10px;margin-top:18px"><button class="dk-b w" data-x>Cancel</button><button class="dk-b p w" data-ok>Save</button></div>`);
      d.querySelector('[data-x]').onclick = () => d.remove();
      d.querySelector('[data-ok]').onclick = async () => { try { await api(`/desk/bills/${x.bill}/rx`, { method: 'POST', body: { patient: $('#fxp').value, address: $('#fxa').value, doctor: $('#fxd').value, reg: $('#fxr').value } }); d.remove(); h1Pane() } catch (e) { toast(e.message) } };
    });
  }
  async function gstPane() {
    const g = await api('/desk/gst?month=' + RC.month);
    const dl = f => `/api/partner/desk/gst/export?month=${RC.month}&fmt=${f}`;
    $('#dkrc').innerHTML = `<div class="dk-row"><section class="dk-c dk-main" style="padding:22px 24px;min-height:360px"><h2 style="margin:0;font-size:19px">GST · ${E(new Date(RC.month + '-01').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' }))}</h2>
      <div class="dk-sum" style="border:0;margin-top:10px"><div><span>Sales (taxable) · ${g.bills} bills</span><span>${R(g.salesTaxable)}</span></div><div><span>GST collected</span><span>${R(g.outputTax)}</span></div><div><span>GST paid on purchases</span><span>${R(g.inputTax)}</span></div>
      <div style="border-top:1px solid rgba(0,0,0,.07);padding-top:10px"><b>${g.credit ? 'Credit carried forward' : 'To pay'}</b><b>${R(g.credit || g.payable)}</b></div></div>
      ${g.byRate.length ? `<div class="dk-tw"><table class="dk-t"><thead><tr><th>GST rate</th><th>Taxable</th><th>CGST</th><th class="r">SGST</th></tr></thead><tbody>${g.byRate.map(x => `<tr><td>${x.rate}%</td><td>${R(x.taxable)}</td><td>${R(x.cgst)}</td><td class="r">${R(x.sgst)}</td></tr>`).join('')}</tbody></table></div>` : ''}</section>
      <div class="dk-c dk-side" style="padding:22px;display:flex;flex-direction:column;gap:12px"><div class="dk-pl g" style="white-space:normal;padding:10px 12px;border-radius:14px">Invoice list ready · GSTR-1 due ${E(new Date(g.gstr1Due).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }))}</div>
      <div class="dk-grid2" style="grid-template-columns:repeat(2,minmax(0,1fr))"><a class="dk-b" href="${dl('tally')}">For Tally</a><a class="dk-b" href="${dl('excel')}">Excel</a></div>
      ${navigator.canShare ? '<button class="dk-b p w" id="dkacc">Send to my accountant</button>' : ''}
      <div class="dk-ai" style="padding:14px 16px;font-size:14px"><i aria-hidden="true">✦</i><span style="flex:1">Figures are drafts from your bills and purchases. Your accountant files the return.</span></div></div></div>`;
    const ab = $('#dkacc'); if (ab) ab.onclick = async () => { try { const r = await fetch(dl('excel'), { credentials: 'same-origin' }); const b = await r.blob(); const f = new File([b], `sales-${RC.month}.csv`, { type: 'text/csv' }); if (navigator.canShare({ files: [f] })) await navigator.share({ files: [f], title: `GST ${RC.month}`, text: `${ME.store.name} · sales for ${RC.month}` }); else location.href = dl('excel') } catch (e) {} };
  }


  // ========================================================================================= LAB
  let LCAT = null;
  async function labCat(force) { if (!LCAT || force) { try { LCAT = await api('/lab/catalog') } catch (e) { LCAT = LCAT || { tests: [], tubes: {}, ranges: [] } } } return LCAT }
  const isSigner = () => ME && ['owner', 'manager', 'doctor', 'pathologist'].includes(ME.user.role);
  const fmtV = (v, dp) => v == null ? '' : Number(v).toFixed(dp == null ? 1 : dp).replace(/\.0+$/, '').replace(/(\.\d*?)0+$/, '$1');
  const FLAG = x => x.crit ? '<span class="dk-pl" style="background:#B42318;color:#fff">Critical</span>' : x.held ? '<span class="dk-pl n">Held · control</span>' : x.flag === 'high' ? '<span class="dk-pl a">High</span>' : x.flag === 'low' ? '<span class="dk-pl a">Low</span>' : x.v != null ? '<span class="dk-pl g">In range</span>' : '';

  // ---- Walk-ins
  const WK = { phone: '', name: '', age: '', sex: '', ref: '', tests: [], pay: 'cash', app: false, send: true, last: {}, q: '' };
  VIEWS.walkin = async () => {
    await labCat();
    shell(`${ME.store.name} · walk-ins`, 'New walk-in', '', `<div class="dk-row"><section class="dk-c dk-main" style="padding:24px;gap:18px" id="wkf"></section><div class="dk-side" style="display:flex;flex-direction:column;gap:16px"><div class="dk-c" style="padding:22px;min-height:180px" id="wkl"></div><div class="dk-c" style="padding:22px" id="wkp"></div></div></div>`);
    drawWk(); drawWkSide();
    api('/lab/visits').then(r => { const hr = $('#dkhr'); if (hr) hr.innerHTML = `<span class="dk-pl g">${r.counts.collected} collected today</span>${r.counts.waiting ? `<span class="dk-pl a">${r.counts.waiting} waiting at the desk</span>` : ''}` }).catch(() => {});
  };
  function drawWk() {
    const el = $('#wkf'), q = WK.q.trim().toLowerCase();
    const tests = LCAT.tests.filter(t => !q || t.name.toLowerCase().includes(q) || t.code.includes(q));
    const lastTxt = Object.entries(WK.last).filter(([a]) => WK.tests.some(c => (LCAT.tests.find(t => t.code === c) || {}).analytes.includes(a))).map(([a, x]) => `${x.name} was ${x.v} on ${new Date(x.t * 1000).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })}`);
    el.innerHTML = `<div class="dk-grid2" style="grid-template-columns:repeat(auto-fit,minmax(200px,1fr))">
        <div><label for="wkph" class="dk-lb">Phone</label><input id="wkph" class="dk-in" inputmode="tel" value="${E(WK.phone)}" placeholder="+91"></div>
        <div><label for="wkn" class="dk-lb">Name</label><input id="wkn" class="dk-in" value="${E(WK.name)}" autocomplete="off"></div>
        <div><label for="wka" class="dk-lb">Age</label><input id="wka" class="dk-in" inputmode="numeric" value="${E(WK.age)}"></div>
        <div><span class="dk-lb">Sex</span><div class="dk-seg" role="tablist" aria-label="Sex">${[['M', 'Male'], ['F', 'Female'], ['O', 'Other']].map(([k, n]) => `<button role="tab" aria-selected="${WK.sex === k}" data-sx="${k}">${n}</button>`).join('')}</div></div>
        <div style="grid-column:1/-1"><label for="wkr" class="dk-lb">Referred by</label><input id="wkr" class="dk-in" value="${E(WK.ref)}" placeholder="Doctor’s name, or leave empty"></div></div>
      ${WK.app ? `<div style="display:flex;gap:12px;align-items:center;padding:14px;border-radius:20px;background:#F3F8F7"><div style="flex:1;min-width:0"><b style="font-size:15px">Uses Urban Health</b><div style="font-size:13.5px;color:#5B6474">Send the report to their app and show it on their body</div></div><button class="dk-sw" role="switch" aria-checked="${WK.send}" aria-label="Send report to their app" id="wksw"></button></div>` : ''}
      <div><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"><h2 style="margin:0;font-size:19px">Tests</h2><label style="display:flex;align-items:center;gap:8px;background:#F1F3F7;border-radius:999px;padding:0 14px;min-height:40px;min-width:min(220px,100%)">${SRCH}<input id="wkq" aria-label="Find a test" placeholder="Find a test" value="${E(WK.q)}" style="border:0;background:none;outline:0;font:500 14.5px inherit;font-family:inherit;flex:1;min-width:0;min-height:38px"></label></div>
        <div class="dk-chips" style="margin-top:12px" id="wkt">${tests.map(t => `<button class="dk-chip" aria-pressed="${WK.tests.includes(t.code)}" data-t="${E(t.code)}" style="${WK.tests.includes(t.code) ? 'background:#1D5BD8;color:#fff' : ''}">${WK.tests.includes(t.code) ? '✓ ' : ''}${E(t.name)} · ${R0(t.price)}</button>`).join('') || '<span style="color:#646D7E">No tests match.</span>'}</div>
        ${lastTxt.length ? `<div class="dk-ai" style="margin-top:12px;padding:12px 14px;font-size:14px"><i aria-hidden="true">✦</i><span style="flex:1">From your own reports: ${E(lastTxt.join('; '))}.</span></div>` : ''}</div>`;
    const ph = $('#wkph'); let tmo;
    ph.oninput = () => { WK.phone = ph.value; clearTimeout(tmo); const d = ph.value.replace(/\D/g, ''); if (d.length >= 10) tmo = setTimeout(async () => { try { const r = await api('/lab/patient', { method: 'POST', body: { phone: d } }); const had = WK.app; WK.app = r.app; WK.last = r.last || {}; if (r.patient && !WK.name) { WK.name = r.patient.name || ''; WK.age = r.patient.age || ''; WK.sex = r.patient.sex || '' } drawWk(); const p = $('#wkph'); p.focus(); p.setSelectionRange(p.value.length, p.value.length) } catch (e) {} }, 350) };
    [['wkn', 'name'], ['wka', 'age'], ['wkr', 'ref']].forEach(([id, k]) => { const i = $('#' + id); i.oninput = () => { WK[k] = i.value } });
    el.querySelectorAll('[data-sx]').forEach(b => b.onclick = () => { WK.sex = b.dataset.sx; el.querySelectorAll('[data-sx]').forEach(x => x.setAttribute('aria-selected', x === b)) });
    const sw = $('#wksw'); if (sw) sw.onclick = () => { WK.send = !WK.send; sw.setAttribute('aria-checked', WK.send) };
    const wq = $('#wkq'); wq.oninput = () => { WK.q = wq.value; drawWk(); const x = $('#wkq'); x.focus(); x.setSelectionRange(x.value.length, x.value.length) };
    el.querySelectorAll('[data-t]').forEach(b => b.onclick = () => { const c = b.dataset.t; WK.tests = WK.tests.includes(c) ? WK.tests.filter(x => x !== c) : WK.tests.concat([c]); drawWk(); drawWkSide() });
  }
  function drawWkSide() {
    const sel = WK.tests.map(c => LCAT.tests.find(t => t.code === c)).filter(Boolean), tubes = {};
    sel.forEach(t => { (tubes[t.tube] = tubes[t.tube] || []).push(t.name + (t.fasting ? ' · fasting' : '')) });
    const total = sel.reduce((a, t) => a + t.price, 0);
    $('#wkl').innerHTML = `<h2 style="margin:0;font-size:19px">Sample labels</h2>${Object.keys(tubes).length ? `<div style="display:flex;flex-direction:column;gap:10px;margin-top:14px">${Object.entries(tubes).map(([k, n]) => `<div style="display:flex;gap:12px;align-items:center;padding:12px;border-radius:18px;background:#F6F7FA"><span style="width:14px;height:40px;border-radius:7px;background:${(LCAT.tubes[k] || {}).color || '#ccc'};flex:none" aria-hidden="true"></span><div style="flex:1;min-width:0"><b>${E((LCAT.tubes[k] || {}).label || k)}</b><div style="font-size:13px;color:#5B6474">${E(n.join(', '))}</div></div></div>`).join('')}</div>` : '<p style="color:#646D7E;font-size:14.5px;margin:14px 0 0">Choose tests to see which tubes to draw.</p>'}`;
    $('#wkp').innerHTML = `<div style="display:flex;justify-content:space-between;align-items:baseline"><b style="font-size:16px">To collect</b><b style="font-size:32px;letter-spacing:-.02em">${R0(total)}</b></div>
      <div class="dk-seg" role="tablist" aria-label="Payment" style="margin-top:14px">${['upi', 'cash', 'card'].map(p => `<button role="tab" aria-selected="${WK.pay === p}" data-pay="${p}">${p === 'upi' ? 'UPI' : p[0].toUpperCase() + p.slice(1)}</button>`).join('')}</div>
      <button class="dk-b p w" id="wkgo" style="margin-top:12px;min-height:52px" ${sel.length ? '' : 'disabled'}>Register and collect ${R0(total)}</button>`;
    $('#wkp').querySelectorAll('[data-pay]').forEach(b => b.onclick = () => { WK.pay = b.dataset.pay; drawWkSide() });
    $('#wkgo').onclick = async () => {
      if (!WK.name.trim()) { toast('Add the patient’s name'); $('#wkn').focus(); return }
      const btn = $('#wkgo'); btn.disabled = true;
      try { const r = await api('/lab/visits', { method: 'POST', body: { name: WK.name, age: parseInt(WK.age, 10) || 0, sex: WK.sex, phone: WK.phone, referred: WK.ref, tests: WK.tests, pay: WK.pay, sendToApp: WK.app && WK.send } });
        const v = r.visit; printLabels(v); await api(`/lab/visits/${v.id}/collected`, { method: 'POST' });
        Object.assign(WK, { phone: '', name: '', age: '', sex: '', ref: '', tests: [], app: false, send: true, last: {}, q: '' }); toast(`Sample ${v.no} registered`); VIEWS.walkin() } catch (e) { toast(e.message); btn.disabled = false }
    };
  }
  function printLabels(v) {
    const w = window.open('', '_blank', 'width=420,height=520'); if (!w) { toast('Allow pop-ups to print labels'); return }
    w.document.write(`<!doctype html><title>Labels ${E(v.no)}</title><style>body{margin:0;font:12px system-ui}.l{width:50mm;height:25mm;padding:2mm 3mm;box-sizing:border-box;border-bottom:1px dashed #bbb;page-break-after:always}.l b{font:700 15px ui-monospace,monospace;letter-spacing:.06em;display:block}.l i{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:4px}</style>${v.labels.map(l => `<div class="l"><b>${E(l.code)}</b>${E(v.patient.name)} · ${E(v.patient.age || '')}${E(v.patient.sex || '')}<br><i style="background:${l.color}"></i>${E(l.label)}<br><small>${E(l.tests.join(', '))}</small></div>`).join('')}<script>print()<\/script>`);
    w.document.close();
  }

  // ---- Results
  const RS = { list: null, sel: '' };
  VIEWS.lresults = async () => {
    shell(`${ME.store.name} · results`, 'Results', `<button class="dk-b" id="rsup">Upload a PDF report</button>`, `<div class="dk-row"><div class="dk-c dk-rsl" style="flex:1 1 250px;min-width:0;padding:10px" id="rsl"><div class="dk-sk" style="height:260px;border-radius:18px"></div></div><div class="dk-main" id="rsm" style="flex:999 1 620px"><div class="dk-c dk-sk" style="height:420px"></div></div></div>`);
    $('#rsup').onclick = () => { view = 'reports'; render() };
    await labCat();
    try { const [a, b] = await Promise.all([api('/lab/visits'), api('/lab/bookings').catch(() => ({ bookings: [] }))]); RS.list = a; RS.bk = b.bookings } catch (e) { $('#rsm').innerHTML = `<div class="dk-c" style="padding:30px">${E(e.message)}</div>`; return }
    if (!RS.list.visits.find(v => v.id === RS.sel)) RS.sel = (RS.list.visits.find(v => v.status !== 'registered') || RS.list.visits[0] || {}).id || '';
    drawRsList(); drawVisit();
  };
  function drawRsList() {
    const vs = RS.list.visits;
    $('#rsl').innerHTML = `<div style="font-size:12.5px;font-weight:700;letter-spacing:.04em;color:#646D7E;padding:10px 12px 4px">TO REPORT · ${vs.length}</div>${vs.length ? vs.map(v => { const crit = v.critical.length, n = v.rows.filter(x => x.v != null).length; return `<button data-v="${v.id}" style="display:block;width:100%;text-align:left;padding:12px;border-radius:18px;border:0;cursor:pointer;font:inherit;color:#0B1220;background:${v.id === RS.sel ? '#E8EFFD' : 'none'}"><b>${E(v.patient.name)}</b><span style="display:block;font-size:13px;color:${crit ? '#B42318' : v.status === 'registered' ? '#8A4B00' : '#5B6474'};font-weight:${crit ? 700 : 500}">${crit ? 'Critical value' : v.status === 'registered' ? 'Sample not collected yet' : n === v.rows.length ? 'Ready to check' : `${n} of ${v.rows.length} results in`} · ${E(v.no)}</span></button>` }).join('') : `<p style="padding:12px;color:#646D7E;margin:0">${(RS.bk || []).length ? 'Tap Enter results on a booking above to start.' : 'Nothing to report. New walk-ins and collected bookings show here.'}</p>`}`;
    const bk = RS.bk || [];
    if (bk.length) $('#rsl').insertAdjacentHTML('afterbegin', `<div style="font-size:12.5px;font-weight:700;letter-spacing:.04em;color:#646D7E;padding:10px 12px 4px">FROM THE APP · ${bk.length}</div>${bk.map(o => `<div style="padding:12px;border-radius:18px;display:flex;gap:10px;align-items:center;flex-wrap:wrap"><div style="flex:1 1 150px;min-width:0"><b>${E(o.member)}</b><span style="display:block;font-size:13px;color:#5B6474">${E(o.tests.slice(0, 3).join(', '))}${o.doctor ? ' · Dr ' + E(o.doctor) : ''}${o.collected ? '' : ' · not collected yet'}</span></div><button class="dk-b sm ${o.collected ? 'p' : ''}" data-bk="${E(o.id)}">Enter results</button></div>`).join('')}<div style="height:1px;background:rgba(0,0,0,.07);margin:6px 12px"></div>`);
    $('#rsl').querySelectorAll('[data-v]').forEach(b => b.onclick = () => { RS.sel = b.dataset.v; drawRsList(); drawVisit() });
    $('#rsl').querySelectorAll('[data-bk]').forEach(b => b.onclick = async () => { b.disabled = true; try { const r = await api(`/lab/bookings/${b.dataset.bk}/visit`, { method: 'POST' }); RS.sel = r.visit.id; VIEWS.lresults() } catch (e) { toast(e.message); b.disabled = false } });
  }
  function drawVisit() {
    const v = RS.list.visits.find(x => x.id === RS.sel), el = $('#rsm');
    if (!v) { const none = !RS.list.visits.length; el.style.display = none || innerWidth <= 860 ? 'none' : ''; $('#rsl').style.minHeight = none ? '0' : ''; el.innerHTML = `<div class="dk-c" style="padding:60px 20px;text-align:center;color:#646D7E;font-size:15px;min-height:420px;display:flex;align-items:center;justify-content:center">Choose a sample on the left.</div>`; return }
    el.style.display = '';
    const crit = v.critical, c = v.checks || {}, held = v.rows.some(x => x.held), missing = v.rows.some(x => x.v == null);
    const deltas = v.rows.filter(x => x.last && x.v != null).map(x => `${x.name} ${fmtV(x.last.v, 2)} → ${fmtV(x.v, 2)}`);
    el.innerHTML = `<div class="dk-c" style="padding:16px 20px;display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:center"><div><b style="font-size:18px">${E(v.patient.name)}</b><span style="color:#5B6474"> · ${E(v.patient.age || '')} ${E(v.patient.sex || '')} · ${E(v.no)}${v.referred ? ' · ' + E(v.referred) : ''}</span></div><div class="dk-chips">${v.orderId ? '<span class="dk-pl t">App booking</span>' : v.sendApp ? '<span class="dk-pl t">Report goes to their app</span>' : ''}${v.collectedAt ? `<span class="dk-pl n">Collected ${E(new Date(v.collectedAt * 1000).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' }))}</span>` : ''}</div></div>
      <div id="rscrit">${crit.length ? critBanner(v) : ''}</div>
      <div class="dk-row"><section class="dk-c dk-main" style="padding:20px 24px"><div class="dk-tw" style="margin:0"><table class="dk-t dk-rt" style="min-width:600px"><thead><tr><th>Test</th><th>Result</th><th>Unit</th><th>Reference</th><th>Last time</th><th class="r">Flag</th></tr></thead><tbody>${v.rows.map(x => `<tr id="rr-${x.analyte}" style="${x.crit ? 'background:#FFF7F6' : ''}"><td><b>${E(x.name)}</b></td><td><input class="dk-in" style="width:96px;min-height:40px;font-weight:700;padding:0 10px" inputmode="decimal" data-a="${x.analyte}" value="${x.v == null ? '' : x.v}" aria-label="${E(x.name)} result" ${v.status === 'signed' ? 'disabled' : ''}></td><td style="color:#5B6474" class="u">${E(x.unit)}</td><td style="color:#5B6474" class="rf" data-l="Ref">${E(x.ref)}</td><td style="color:#5B6474" class="ls" data-l="Last">${x.last ? `${fmtV(x.last.v, 2)} · ${E(new Date(x.last.t * 1000).toLocaleDateString('en-IN', { month: 'short' }))}` : '—'}</td><td class="r" data-f="${x.analyte}">${FLAG(x)}</td></tr>`).join('')}</tbody></table></div>
        ${deltas.length ? `<div class="dk-ai" style="margin-top:14px;padding:12px 14px;font-size:14px"><i aria-hidden="true">✦</i><span style="flex:1">Since this patient’s last report here: ${E(deltas.join('; '))}.</span></div>` : ''}</section>
      <div class="dk-c dk-side" style="flex:1 1 300px;padding:22px;display:flex;flex-direction:column;gap:12px" id="rsside"></div></div>`;
    drawSide(v);
    let t;
    el.querySelectorAll('input[data-a]').forEach(i => i.oninput = () => { clearTimeout(t); t = setTimeout(() => saveVals(v), 450) });
    el.querySelectorAll('input[data-a]').forEach(i => i.onkeydown = e => { if (e.key === 'Enter') { const all = [...el.querySelectorAll('input[data-a]')], n = all[all.indexOf(i) + 1]; if (n) n.focus(); else i.blur() } });
  }
  function critBanner(v) {
    return `<div style="margin-top:16px;padding:18px 22px;border-radius:26px;background:#FDECEA;display:flex;gap:16px;align-items:center;flex-wrap:wrap"><span style="width:44px;height:44px;border-radius:50%;background:#B42318;display:inline-flex;align-items:center;justify-content:center;flex:none"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M12 8v5M12 16.5h.01"/><path d="M10.3 3.9L2.6 17a2 2 0 0 0 1.7 3h15.4a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg></span><div style="flex:1 1 320px;min-width:0;color:#5C1410"><b style="font-size:16.5px">${E(v.critical.map(x => `${x.name} ${fmtV(x.v, 2)} ${x.unit}`).join(', '))} is in your critical range</b><div style="font-size:14.5px;margin-top:3px;line-height:1.45">Rule out a damaged sample, then the doctor must hear it from you before you sign.</div></div></div>`;
  }
  function drawSide(v) {
    const el = $('#rsside'), c = v.checks || {}, crit = v.critical.length, held = v.rows.some(x => x.held), missing = v.rows.some(x => x.v == null);
    if (v.status === 'signed') { el.innerHTML = `<h2 style="margin:0;font-size:19px">Signed</h2><p style="margin:0;color:#5B6474">${v.sendApp || v.orderId ? 'Sent to the patient’s app.' : 'Print the report, or send the patient their link.'}</p><a class="dk-b p w" href="/api/partner/lab/visits/${v.id}/report.pdf" target="_blank" rel="noopener">Open report</a><div id="rslink"></div>`;
      api(`/lab/visits/${v.id}/link`).then(r => { const h = $('#rslink'); if (h && r.link) { h.innerHTML = linkCard(r.link, r.name, r.lab); wireLink(h, r.link, r.name, r.lab) } }).catch(() => { }); return }
    const ck = (on, label, act) => `<div style="display:flex;gap:10px;align-items:center;font-size:14.5px"><button class="dk-ck" role="checkbox" aria-checked="${!!on}" aria-label="${E(label)}" data-ck="${act}">${on ? CHECK : ''}</button><span style="flex:1">${label}</span></div>`;
    el.innerHTML = `<h2 style="margin:0;font-size:19px">${crit ? 'Before you sign' : 'Report'}</h2>
      ${crit ? `<div style="display:flex;flex-direction:column;gap:10px">${ck(c.sample, 'Sample checked for damage', 'sample')}
        <div style="display:flex;gap:10px;align-items:center;font-size:14.5px"><span class="dk-ck" aria-hidden="true" style="${c.rerun ? 'border:0;background:#16A34A' : ''}">${c.rerun ? CHECK : ''}</span><span style="flex:1;min-width:0">Rerun result</span><input class="dk-in" id="rsrr" inputmode="decimal" style="width:96px;min-height:40px;padding:0 10px" value="${c.rerun ? E(Object.values(c.rerun)[0]) : ''}" aria-label="Rerun value"></div>
        ${v.refer && v.refer.phone && !c.called ? `<a class="dk-b r sm" href="tel:${E(v.refer.phone)}" style="align-self:flex-start">Call Dr ${E(v.refer.doctor)}</a>` : ''}
        ${c.called ? ck(true, `Told ${E(c.called.note)} · ${new Date(c.called.t * 1000).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' })}`, 'uncall') : `<div style="display:flex;flex-direction:column;gap:8px"><label class="dk-lb" for="rscl" style="margin:0">Spoke to the doctor</label><input class="dk-in" id="rscl" placeholder="Who did you tell?" style="min-height:44px"><button class="dk-b sm" id="rscb" style="align-self:flex-start">Save</button></div>`}</div>` : ''}
      ${c.hold ? `<div style="padding:12px 14px;border-radius:18px;background:#FFF4E0;color:#7A4A00;font-size:14.5px;display:flex;gap:10px;align-items:center;flex-wrap:wrap"><span style="flex:1 1 160px"><b>Held for a rerun</b><br>by ${E(c.hold.by)} · nothing is sent until you release it</span><button class="dk-b sm" id="rsrel">Release</button></div>` : ''}
      ${held ? '<div class="dk-pl n" style="white-space:normal;padding:10px 12px;border-radius:14px">A control failed for one of these tests. Rerun it on the Quality page before releasing.</div>' : ''}
      <div style="padding:12px 14px;border-radius:18px;background:#F6F7FA;font-size:14px;line-height:1.45">${v.orderId || v.sendApp ? 'Signing sends the report to the patient’s app' + (v.refer ? ` and to Dr ${E(v.refer.doctor)}` : '') + (crit ? ', with the critical value at the top. Your call and the time are logged.' : '.') : 'Signing makes the PDF report on your letterhead to print or share.'}</div>
      ${isSigner() ? `<button class="dk-b w ${crit ? 'r' : 'p'}" id="rssign" style="min-height:54px" ${missing || held || c.hold ? 'disabled' : ''}>${c.hold ? 'Held for a rerun' : missing ? 'Enter every result to sign' : crit ? 'Sign and alert now' : 'Sign and send report'}</button>` : '<p class="dk-note">The pathologist or the owner signs reports.</p>'}${c.hold ? '' : '<button class="dk-b q sm" id="rshold" style="align-self:center">Hold for a rerun</button>'}`;
    const hb = $('#rshold'); if (hb) hb.onclick = () => check(v, { hold: true });
    el.querySelectorAll('[data-ck]').forEach(b => b.onclick = () => check(v, b.dataset.ck === 'sample' ? { sample: !c.sample } : { called: '' }));
    const rr = $('#rsrr'); if (rr) rr.onchange = () => { const a = v.critical[0]; if (a && rr.value) check(v, { rerun: { [a.analyte]: parseFloat(rr.value) } }) };
    const rl = $('#rsrel'); if (rl) rl.onclick = () => check(v, { hold: false });
    const cb = $('#rscb'); if (cb) cb.onclick = () => { const n = $('#rscl').value.trim(); if (n) check(v, { called: n }) };
    const sb = $('#rssign'); if (sb) sb.onclick = async () => { sb.disabled = true; try { const r = await api(`/lab/visits/${v.id}/sign`, { method: 'POST' }); toast(r.sent ? 'Signed and sent' : 'Signed'); window.open(`/api/partner/lab/visits/${v.id}/report.pdf`, '_blank', 'noopener'); VIEWS.lresults() } catch (e) { toast(e.message); sb.disabled = false } };
  }
  async function check(v, body) { try { const r = await api(`/lab/visits/${v.id}/checks`, { method: 'POST', body }); Object.assign(v, { checks: r.visit.checks }); drawSide(v) } catch (e) { toast(e.message) } }
  async function saveVals(v) {
    const vals = {}; document.querySelectorAll('#rsm input[data-a]').forEach(i => { const x = i.value.trim(); vals[i.dataset.a] = x === '' ? null : parseFloat(x) });
    try { const r = await api(`/lab/visits/${v.id}/results`, { method: 'PUT', body: { values: vals } }); const nv = r.visit;
      nv.rows.forEach(x => { const old = v.rows.find(o => o.analyte === x.analyte); if (old) x.last = old.last; const f = document.querySelector(`[data-f="${x.analyte}"]`); if (f) f.innerHTML = FLAG(x); const tr = $('#rr-' + x.analyte); if (tr) tr.style.background = x.crit ? '#FFF7F6' : '' });
      Object.assign(v, { rows: nv.rows, critical: nv.critical, status: nv.status }); const i = RS.list.visits.findIndex(x => x.id === v.id); RS.list.visits[i] = v;
      $('#rscrit').innerHTML = v.critical.length ? critBanner(v) : ''; drawSide(v); drawRsList() } catch (e) { toast(e.message) }
  }

  // ---- Sent reports: the link each patient gets with their signed report, and what happened to it
  const linkMsg = (l, name, lab) => `Dear ${name || 'patient'}, your report from ${lab} is ready.\nOpen it here: ${l.url}\n${l.phone ? 'To open it, enter the last 4 digits of the mobile number you gave us. ' : ''}The link works for 7 days.`;
  const linkState = l => !l ? ['n', 'No link'] : l.savedAt ? ['g', 'Saved to their app'] : l.locked ? ['r', 'Locked'] : !l.live ? ['n', 'Ended'] : l.openedAt ? ['t', 'Opened'] : ['a', 'Not opened yet'];
  function linkCard(l, name, lab) {
    const st = linkState(l);
    return `<div style="padding:14px;border-radius:20px;background:#F6F7FA;display:flex;flex-direction:column;gap:10px"><div style="display:flex;justify-content:space-between;gap:8px;align-items:center;flex-wrap:wrap"><b style="font-size:15px">Patient link</b><span class="dk-pl ${st[0]}">${st[1]}</span></div>
      <div style="font-size:13.5px;line-height:1.45;color:#3D4654;white-space:pre-wrap;overflow-wrap:anywhere;background:#fff;border-radius:14px;padding:10px 12px">${E(linkMsg(l, name, lab))}</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap"><button class="dk-b sm p" data-lc>Copy message</button><a class="dk-b sm" data-lw target="_blank" rel="noopener" href="https://wa.me/?text=${encodeURIComponent(linkMsg(l, name, lab))}">WhatsApp</a><button class="dk-b sm" data-lq>Print QR</button></div>
      <div style="font-size:12.5px;color:#646D7E">Sent from your own number, in your lab’s name. The patient opens the report without installing anything.</div></div>`;
  }
  function wireLink(root, l, name, lab) {
    const c = root.querySelector('[data-lc]'); if (c) c.onclick = async () => { try { await navigator.clipboard.writeText(linkMsg(l, name, lab)); toast('Message copied') } catch (e) { toast('Select the message and copy it') } };
    const q = root.querySelector('[data-lq]'); if (q) q.onclick = () => printQR(l, name, lab);
  }
  function printQR(l, name, lab) {
    const w = window.open('', '_blank', 'width=420,height=560'); if (!w) { toast('Allow pop-ups to print the QR'); return }
    w.document.write(`<!doctype html><title>Report link</title><style>body{margin:0;font:14px system-ui;text-align:center;padding:18px}h1{font-size:18px;margin:0 0 2px}p{margin:6px 0;color:#333}img{width:60mm;height:60mm;margin:8px auto;display:block}small{color:#555}</style><h1>${E(lab)}</h1><p>${E(name || '')}</p><img src="/api/partner/lab/links/${E(l.id)}/qr.svg"><p><b>Scan to open your report on your phone</b></p><small>${l.phone ? 'Enter the last 4 digits of your mobile number. ' : ''}Works for 7 days.</small>`);
    w.document.close();
    // no inline onload (strict CSP, 13 Dec 2026): print once the QR has loaded
    const qi = w.document.querySelector('img'); if (qi) { if (qi.complete) setTimeout(() => w.print(), 200); else qi.addEventListener('load', () => setTimeout(() => w.print(), 200)) }
  }
  VIEWS.lsent = async () => {
    shell(`${ME.store.name} · last 30 days`, 'Sent reports', `<button class="dk-b p" id="lsup">Send a signed PDF</button>`, `<div class="dk-k" id="lsk"><div class="dk-c dk-sk" style="height:96px"></div><div class="dk-c dk-sk" style="height:96px"></div><div class="dk-c dk-sk" style="height:96px"></div></div><div class="dk-c" style="margin-top:14px;padding:8px 20px 14px" id="lst"><div class="dk-sk" style="height:220px;border-radius:18px;margin-top:10px"></div></div>`);
    $('#lsup').onclick = sendPdf;
    let d; try { d = await api('/lab/sent') } catch (e) { $('#lst').innerHTML = `<div style="padding:26px 0;color:#5B6474">${E(e.message)}</div>`; return }
    const k = d.week, K = (n, t, s) => `<div class="dk-c" style="padding:18px 22px"><div style="font-size:34px;font-weight:700;letter-spacing:-.02em;line-height:1.1">${n}</div><div style="font-size:15px;font-weight:600;margin-top:4px">${t}</div><div style="font-size:13px;color:#646D7E">${s}</div></div>`;
    $('#lsk').innerHTML = K(k.sent, 'Reports sent', 'this week') + K(k.opened, 'Opened by the patient', k.sent ? Math.round(k.opened * 100 / k.sent) + '% of those sent' : 'this week') + K(k.saved, 'Saved to their family app', 'they will see their next report from you there') + K(d.recheck || 0, 'Planning a recheck', 'families who set a reminder for a test from you');
    const lab = ME.store.name, when = t => t ? new Date(t * 1000).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }) + ' · ' + new Date(t * 1000).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' }) : '';
    $('#lst').innerHTML = d.rows.length ? `<div class="dk-tw"><table class="dk-t" style="min-width:720px"><thead><tr><th>Patient</th><th>Tests</th><th>Signed</th><th>Patient link</th><th></th></tr></thead><tbody>${d.rows.map((x, i) => { const st = x.app && !(x.link && x.link.openedAt) ? ['g', 'In their app'] : linkState(x.link), l = x.link;
      return `<tr><td><b>${E(x.name)}</b><div style="font-size:13px;color:#646D7E">${E(x.phone || 'No mobile number')}</div></td><td style="white-space:normal">${E(x.tests.join(', '))}</td><td>${E(when(x.signedAt))}</td><td><span class="dk-pl ${st[0]}">${st[1]}</span>${l && l.opens > 1 ? `<div style="font-size:12.5px;color:#646D7E;margin-top:3px">Opened ${l.opens} times</div>` : ''}</td>
        <td style="text-align:right;white-space:nowrap">${l && l.live ? `<button class="dk-b sm" data-cp="${i}">Copy message</button> <button class="dk-b sm" data-qr="${i}">Print QR</button>` : x.visit ? `<button class="dk-b sm" data-nl="${i}">New link</button>` : ''}</td></tr>` }).join('')}</tbody></table></div>`
      : `<div style="padding:44px 10px;text-align:center;color:#5B6474;font-size:15px"><b style="display:block;font-size:17px;color:#0B1220;margin-bottom:4px">No reports sent yet</b>When you sign a report, the patient’s link appears here. If you use other lab software, send its signed PDF with the button above.</div>`;
    const R = d.rows;
    $('#lst').querySelectorAll('[data-cp]').forEach(b => b.onclick = async () => { const x = R[b.dataset.cp]; try { await navigator.clipboard.writeText(linkMsg(x.link, x.name, lab)); toast('Message copied') } catch (e) { toast('Copy is not available in this browser') } });
    $('#lst').querySelectorAll('[data-qr]').forEach(b => b.onclick = () => { const x = R[b.dataset.qr]; printQR(x.link, x.name, lab) });
    $('#lst').querySelectorAll('[data-nl]').forEach(b => b.onclick = async () => { b.disabled = true; try { await api(`/lab/visits/${R[b.dataset.nl].visit}/link`, { method: 'POST' }); toast('New link ready'); VIEWS.lsent() } catch (e) { toast(e.message); b.disabled = false } });
  };
  function sendPdf() {
    const d = sheet(`<h2>Send a signed PDF</h2><p style="margin:0 0 14px;color:#5B6474;font-size:14.5px">For reports made in your own lab software. The patient gets a private link to this PDF.</p><div style="display:flex;flex-direction:column;gap:12px">
      <div><label class="dk-lb" for="spn">Patient’s name</label><input class="dk-in" id="spn" autocomplete="off" placeholder="As printed on the report"></div>
      <div><label class="dk-lb" for="spp">Mobile number</label><input class="dk-in" id="spp" inputmode="numeric" autocomplete="off" placeholder="10 digits"></div>
      <div><span class="dk-lb">Sex</span><div class="dk-seg" role="tablist" aria-label="Sex">${[['M', 'Male'], ['F', 'Female'], ['O', 'Other']].map(([k, n]) => `<button role="tab" aria-selected="false" data-sx="${k}">${n}</button>`).join('')}</div></div>
      <div><span class="dk-lb">Signed report</span><label style="display:flex;align-items:center;gap:12px;padding:14px 16px;border-radius:18px;background:#F1F3F7;cursor:pointer"><input type="file" id="spf" accept="application/pdf" style="position:absolute;opacity:0;width:1px;height:1px"><span class="dk-b sm" style="pointer-events:none">Choose PDF</span><span id="spfn" style="flex:1;min-width:0;overflow-wrap:anywhere;font-size:14.5px;color:#5B6474">No file chosen</span></label></div>
      <div id="spo"></div></div><div style="display:flex;gap:10px;margin-top:16px"><button class="dk-b w" data-x>Close</button><button class="dk-b p w" data-ok>Make the link</button></div>`);
    let sex = '';
    d.querySelectorAll('[data-sx]').forEach(b => b.onclick = () => { sex = b.dataset.sx; d.querySelectorAll('[data-sx]').forEach(x => x.setAttribute('aria-selected', x === b)) });
    const f = d.querySelector('#spf'); f.onchange = () => { d.querySelector('#spfn').textContent = f.files[0] ? f.files[0].name : 'No file chosen' };
    d.querySelector('[data-x]').onclick = () => { d.remove(); if (view === 'lsent') VIEWS.lsent() };
    const ok = d.querySelector('[data-ok]');
    ok.onclick = async () => {
      const name = d.querySelector('#spn').value.trim(), phone = d.querySelector('#spp').value.replace(/\D/g, '');
      if (name.length < 2) { toast('Add the patient’s name'); return } if (phone.length !== 10) { toast('Enter the 10-digit mobile number'); return } if (!f.files[0]) { toast('Choose the signed PDF'); return }
      const fd = new FormData(); fd.append('file', f.files[0]); fd.append('name', name); fd.append('phone', phone); fd.append('sex', sex);
      ok.disabled = true;
      try { const r = await api('/lab/links/upload', { method: 'POST', raw: true, body: fd }); const o = d.querySelector('#spo'); o.innerHTML = linkCard(r.link, name, ME.store.name); wireLink(o, r.link, name, ME.store.name); ok.style.display = 'none'; o.scrollIntoView({ block: 'nearest' }) } catch (e) { toast(e.message); ok.disabled = false }
    };
  }

  // ---- Quality and machines
  const QC = { analyte: '', level: 1 };
  // ----------------------------------------------------------------------------------------- reference ranges
  // The lab prints its own ranges. Until it saves one, a test uses the common adult starting value, marked as such.
  const RG_GROUPS = [['Blood count', ['hb', 'wbc', 'plt', 'rbc', 'pcv', 'esr']], ['Sugar', ['glu_f', 'glu_pp', 'hba1c']], ['Lipids', ['tc', 'ldl', 'hdl', 'tg']],
    ['Liver', ['bili', 'alt', 'ast', 'alp', 'alb']], ['Kidney and salts', ['creat', 'urea', 'uric', 'na', 'k']], ['Thyroid', ['tsh', 't3', 't4']], ['Vitamins and inflammation', ['vitd', 'b12', 'crp']]];
  const rgCan = () => ME && ['owner', 'manager', 'doctor', 'pathologist'].includes(ME.user.role);
  const nf = v => v === null || v === undefined ? '' : Number(v).toLocaleString('en-IN', { maximumFractionDigits: 3 });
  const rgTxt = (lo, hi) => lo != null && hi != null ? `${nf(lo)} – ${nf(hi)}` : hi != null ? `Up to ${nf(hi)}` : lo != null ? `${nf(lo)} or more` : '—';
  VIEWS.lranges = async () => {
    if (!document.getElementById('dkrgcss')) { const st = document.createElement('style'); st.id = 'dkrgcss'; st.textContent = '@media (min-width:761px){.dk-rgt{table-layout:fixed}}@media (max-width:760px){.dk-rgt colgroup{display:none}.dk-rgt td{width:auto!important}}'; document.head.appendChild(st) }
    shell(`${ME.store.name} · what your reports print`, 'Reference ranges', '', `<div class="dk-c" style="padding:20px 24px" id="rgx"><div class="dk-sk" style="height:420px;border-radius:18px"></div></div>`);
    const L = await labCat(true), by = {}; (L.ranges || []).forEach(x => by[x.analyte] = x);
    const own = (L.ranges || []).filter(x => x.own).length, all = (L.ranges || []).length, seen = new Set();
    const hr = $('#dkhr'); if (hr) hr.innerHTML = `<span class="dk-pl ${own === all ? 'g' : 'a'}">${own} of ${all} are your own</span>`;
    const groups = RG_GROUPS.map(([g, ks]) => [g, ks.filter(k => by[k] && !seen.has(k) && seen.add(k))]).concat([['Other', Object.keys(by).filter(k => !seen.has(k))]]).filter(([, ks]) => ks.length);
    $('#rgx').innerHTML = `<div style="display:flex;gap:12px;align-items:flex-start;padding:14px 16px;border-radius:18px;background:#F1F3F7;font-size:14.5px;line-height:1.5;color:#3D4654"><span aria-hidden="true" style="font-size:18px">ⓘ</span><span>Every report you sign prints these ranges, and results are flagged high, low or critical against them. <b>Starting values</b> are common adult ranges: check each against your kit insert and save your own.${rgCan() ? '' : ' The pathologist or the owner changes them.'}</span></div>
      ${groups.map(([g, ks]) => `<h2 style="margin:22px 0 0;font-size:17px">${E(g)}</h2><div class="dk-tw"><table class="dk-t dk-rgt"><colgroup><col style="width:26%"><col style="width:17%"><col style="width:14%"><col style="width:23%"><col style="width:13%"><col style="width:7%"></colgroup><thead><tr><th>Test</th><th>Normal</th><th>Women</th><th>Critical</th><th></th><th></th></tr></thead><tbody>
        ${ks.map(k => { const x = by[k]; return `<tr><td><b>${E(x.name)}</b><small>${E(x.unit)}</small></td><td>${E(rgTxt(x.lo, x.hi))}</td><td>${x.loF != null || x.hiF != null ? E(rgTxt(x.loF, x.hiF)) : '<span style="color:#7A8394">Same</span>'}</td>
          <td>${x.critLo != null || x.critHi != null ? E([x.critLo != null ? 'below ' + nf(x.critLo) : '', x.critHi != null ? 'above ' + nf(x.critHi) : ''].filter(Boolean).join(' · ')) : '<span style="color:#7A8394">None</span>'}</td>
          <td>${x.own ? '<span class="dk-pl g">Your range</span>' : '<span class="dk-pl a">Starting value</span>'}</td><td class="r">${rgCan() ? `<button class="dk-b sm q" data-rg="${E(k)}">Edit</button>` : ''}</td></tr>` }).join('')}</tbody></table></div>`).join('')}`;
    $('#rgx').querySelectorAll('[data-rg]').forEach(b => b.onclick = () => editRange(by[b.dataset.rg]));
  };
  function editRange(x) {
    const f = (id, lab, v) => `<label style="display:block;flex:1;min-width:120px"><span class="dk-note" style="display:block;margin:0 0 6px;font-weight:600;color:#3D4654">${lab}</span><input class="dk-in" id="${id}" inputmode="decimal" value="${E(nf(v).replace(/,/g, ''))}" autocomplete="off"></label>`;
    const d = sheet(`<h2>${E(x.name)}</h2><p class="dk-note" style="margin:-6px 0 16px">${x.own ? 'Your saved range' : 'Starting value: check it against your kit insert'} · leave a box empty when your report prints no limit there</p>
      <div style="display:flex;gap:12px;flex-wrap:wrap">${f('rgu', 'Unit', null)}</div>
      <h3 style="margin:16px 0 8px;font-size:15px">Normal range</h3><div style="display:flex;gap:12px;flex-wrap:wrap">${f('rglo', 'Low', x.lo)}${f('rghi', 'High', x.hi)}</div>
      <h3 style="margin:16px 0 8px;font-size:15px">Women, if different</h3><div style="display:flex;gap:12px;flex-wrap:wrap">${f('rglf', 'Low', x.loF)}${f('rghf', 'High', x.hiF)}</div>
      <h3 style="margin:16px 0 8px;font-size:15px">Critical: call the doctor before signing</h3><div style="display:flex;gap:12px;flex-wrap:wrap">${f('rgcl', 'Below', x.critLo)}${f('rgch', 'Above', x.critHi)}</div>
      <p id="rgerr" role="alert" style="color:#B42318;font-size:14px;margin:12px 0 0;min-height:1em"></p>
      <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:12px;flex-wrap:wrap">${x.own ? '<button class="dk-b sm q" data-rs style="margin-right:auto">Use starting values</button>' : ''}<button class="dk-b sm q" data-x>Cancel</button><button class="dk-b sm p" data-ok>Save range</button></div>`);
    d.querySelector('#rgu').value = x.unit || '';
    const num = id => { const v = d.querySelector('#' + id).value.replace(/,/g, '').trim(); return v === '' ? null : Number(v) };
    d.querySelector('[data-x]').onclick = () => d.remove();
    const rs = d.querySelector('[data-rs]'); if (rs) rs.onclick = async () => { try { await api(`/lab/ranges/${encodeURIComponent(x.analyte)}`, { method: 'DELETE' }); d.remove(); toast('Back to starting values'); VIEWS.lranges() } catch (e) { d.querySelector('#rgerr').textContent = e.message } };
    const ok = d.querySelector('[data-ok]');
    ok.onclick = async () => {
      const body = { analyte: x.analyte, unit: d.querySelector('#rgu').value.trim(), lo: num('rglo'), hi: num('rghi'), loF: num('rglf'), hiF: num('rghf'), critLo: num('rgcl'), critHi: num('rgch') };
      if (Object.values(body).some(v => typeof v === 'number' && !isFinite(v))) { d.querySelector('#rgerr').textContent = 'Use numbers only, like 13.5'; return }
      ok.disabled = true;
      try { await api('/lab/ranges', { method: 'PUT', body }); d.remove(); toast(`${x.name}: your range is saved`); VIEWS.lranges() } catch (e) { d.querySelector('#rgerr').textContent = e.message; ok.disabled = false }
    };
  }

  VIEWS.quality = async () => {
    shell(`${ME.store.name} · morning checks`, 'Machines and quality', `<button class="dk-b" id="qcdev">Add a machine</button>`, `<div class="dk-k" id="qcd" style="grid-template-columns:repeat(auto-fit,minmax(260px,1fr))"><div class="dk-c dk-sk" style="height:96px"></div><div class="dk-c dk-sk" style="height:96px"></div><div class="dk-c dk-sk" style="height:96px"></div></div><div class="dk-row" style="margin-top:18px"><section class="dk-c dk-main" style="padding:20px 24px;min-height:380px" id="qcc"></section><div class="dk-c dk-side" style="flex:1 1 320px;padding:22px;display:flex;flex-direction:column;gap:12px;min-height:380px" id="qcs"></div></div>`);
    $('#qcdev').onclick = addDevice;
    let d, q; try { [d, q] = await Promise.all([api('/lab/devices'), api(`/lab/qc?analyte=${QC.analyte}&level=${QC.level}`)]) } catch (e) { toast(e.message); return }
    QC.analyte = q.analyte; QC.level = q.level;
    const ST = { ok: ['g', 'Connected'], check: ['a', 'Check control'], offline: ['r', 'Offline'] };
    $('#qcd').innerHTML = d.devices.length ? d.devices.map(x => `<div class="dk-c" style="padding:20px 22px"><div style="display:flex;justify-content:space-between;gap:8px;align-items:center"><b style="font-size:16px">${E(x.name)}</b><button class="dk-pl ${ST[x.status][0]}" data-dev="${x.id}" data-off="${x.status === 'offline' ? 0 : 1}" style="border:0;cursor:pointer;min-height:30px" title="Tap to mark ${x.status === 'offline' ? 'back online' : 'offline'}">${ST[x.status][1]}</button></div><div style="font-size:13.5px;color:#5B6474;margin-top:6px">${E([x.model, x.note].filter(Boolean).join(' · '))}</div></div>`).join('')
      : `<div class="dk-c" style="padding:20px 22px;grid-column:1/-1;color:#5B6474">Add your analysers to see their status and which results their controls hold.</div>`;
    document.querySelectorAll('[data-dev]').forEach(b => b.onclick = async () => { await api(`/lab/devices/${b.dataset.dev}`, { method: 'POST', body: { name: '', offline: b.dataset.off === '1' } }); VIEWS.quality() });
    drawQC(q);
  };
  function drawQC(q) {
    const c = $('#qcc'), s = $('#qcs');
    const chips = q.controls.map(x => `<button class="dk-chip" aria-pressed="${x.analyte === q.analyte && x.level === q.level}" data-qa="${x.analyte}" data-ql="${x.level}">${E(x.name)}${q.controls.filter(y => y.analyte === x.analyte).length > 1 ? ' L' + x.level : ''}</button>`).join('');
    if (!q.target) { c.innerHTML = `<h2 style="margin:0 0 10px;font-size:19px">Daily controls</h2><p style="color:#5B6474;font-size:15px;margin:0 0 14px">Set the target and SD from your control material’s insert. Then record each morning’s run here.</p><div class="dk-chips">${chips}</div>`; s.innerHTML = targetForm(q); bindTarget(); c.querySelectorAll('[data-qa]').forEach(b => b.onclick = () => { QC.analyte = b.dataset.qa; QC.level = +b.dataset.ql; VIEWS.quality() }); return }
    const m = q.target.mean, sd = q.target.sd, runs = q.runs, W = 810, X = i => 40 + i * (700 / Math.max(19, runs.length - 1)), Y = v => 130 - ((v - m) / sd) * 30;
    const lines = [[0, '#3D4654', `Mean ${m}`], [1, '#B9C0CC', '+1 SD'], [-1, '#B9C0CC', '−1 SD'], [2, '#E0A44A', '+2 SD'], [-2, '#E0A44A', '−2 SD'], [3, '#D9534F', '+3 SD'], [-3, '#D9534F', '−3 SD']].map(([k, col, lab]) => `<line x1="36" x2="752" y1="${130 - k * 30}" y2="${130 - k * 30}" stroke="${col}" stroke-width="${k ? 1 : 1.5}" ${k ? 'stroke-dasharray="4 4"' : ''}/><text x="756" y="${134 - k * 30}" font-size="11" fill="#646D7E">${lab}</text>`).join('');
    const pts = runs.map((r, i) => [X(i), Math.max(8, Math.min(252, Y(r.v))), r]);
    const svg = `<svg viewBox="0 0 ${W} 260" width="100%" role="img" aria-label="${E(q.name)} control, last ${runs.length} runs" style="display:block">${lines}${pts.length > 1 ? `<polyline points="${pts.map(p => p[0].toFixed(0) + ',' + p[1].toFixed(0)).join(' ')}" fill="none" stroke="#1D5BD8" stroke-width="2"/>` : ''}${pts.map((p, i) => `<circle cx="${p[0].toFixed(0)}" cy="${p[1].toFixed(0)}" r="${i === pts.length - 1 ? 6 : 4}" fill="${p[2].rule ? (p[2].rule === '1-2s' ? '#8A4B00' : '#B42318') : '#1D5BD8'}"/>`).join('')}</svg>`;
    c.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"><div><h2 style="margin:0;font-size:19px">${E(q.name)} · level ${q.level} control · last ${runs.length} runs</h2><div style="font-size:13.5px;color:#5B6474;margin-top:2px">Target ${m} ${E(q.unit)} · 1 SD = ${sd}${q.target.lot ? ' · lot ' + E(q.target.lot) : ''}</div></div><div class="dk-chips">${chips}</div></div>
      <div style="margin-top:12px;overflow-x:auto"><div style="min-width:560px">${runs.length ? svg : '<p style="color:#646D7E;padding:40px 0;text-align:center">No runs yet. Record this morning’s control.</p>'}</div></div>`;
    c.querySelectorAll('[data-qa]').forEach(b => b.onclick = () => { QC.analyte = b.dataset.qa; QC.level = +b.dataset.ql; VIEWS.quality() });
    const last = runs[runs.length - 1], st = q.state[q.analyte];
    const RULE = { '1-2s': 'Above 2 SD, a warning. Rerun the control before releasing these results.', '1-3s': 'Beyond 3 SD. Reject the run: patient results are held.', '2-2s': 'Two runs in a row beyond 2 SD on the same side. Results are held.', 'R-4s': 'Runs 4 SD apart. Results are held.', '4-1s': 'Four runs in a row beyond 1 SD on one side. Results are held.', '10x': 'Ten runs in a row on one side of the mean. Results are held.' };
    s.innerHTML = `<h2 style="margin:0;font-size:19px">${last ? `Latest run: ${last.v} ${E(q.unit)}` : 'No run today'}</h2>
      ${last && last.rule ? `<div style="padding:12px 14px;border-radius:18px;background:${last.rule === '1-2s' ? '#FFF4E0;color:#6B3F00' : '#FDECEA;color:#5C1410'};font-size:14.5px;line-height:1.45"><b>${E(last.rule)}.</b> ${E(RULE[last.rule] || '')}</div>` : last ? '<div class="dk-pl g" style="white-space:normal;padding:10px 12px;border-radius:14px">Passed. Results are released as usual.</div>' : ''}
      ${q.note ? `<div class="dk-ai" style="padding:12px 14px;font-size:14px"><i aria-hidden="true">✦</i><span style="flex:1">${E(q.note)}</span></div>` : ''}
      <div><label class="dk-lb" for="qcv">Record a control run</label><div style="display:flex;gap:8px"><input class="dk-in" id="qcv" inputmode="decimal" placeholder="${E(q.unit)}" style="min-height:48px"><button class="dk-b p" id="qcgo">Save</button></div></div>
      <button class="dk-b w" id="qct">Change target</button>
      <p class="dk-note">Every run and action is kept for your NABL audit.</p>`;
    $('#qcgo').onclick = async () => { const v = parseFloat($('#qcv').value); if (isNaN(v)) return; try { const r = await api('/lab/qc', { method: 'POST', body: { analyte: q.analyte, level: q.level, value: v, action: last && last.rule ? 'Rerun after ' + last.rule : '' } }); toast(r.state === 'pass' ? 'Passed' : r.state === 'warn' ? 'Warning: rerun before releasing' : 'Rejected: results held'); VIEWS.quality() } catch (e) { toast(e.message) } };
    $('#qct').onclick = () => { s.innerHTML = targetForm(q); bindTarget() };
  }
  function targetForm(q) {
    const opts = (LCAT ? LCAT.ranges : []).map(r => `<option value="${r.analyte}" ${r.analyte === q.analyte ? 'selected' : ''}>${E(r.name)}</option>`).join('');
    return `<h2 style="margin:0;font-size:19px">Control target</h2><div><label class="dk-lb" for="qta">Test</label><select class="dk-in" id="qta">${opts}</select></div><div class="dk-grid2" style="grid-template-columns:repeat(3,minmax(0,1fr))"><div><label class="dk-lb" for="qtl">Level</label><input class="dk-in" id="qtl" inputmode="numeric" value="${q.level || 1}"></div><div><label class="dk-lb" for="qtm">Target</label><input class="dk-in" id="qtm" inputmode="decimal" value="${q.target ? q.target.mean : ''}"></div><div><label class="dk-lb" for="qts">1 SD</label><input class="dk-in" id="qts" inputmode="decimal" value="${q.target ? q.target.sd : ''}"></div></div><div><label class="dk-lb" for="qtlot">Reagent lot</label><input class="dk-in" id="qtlot" value="${q.target ? E(q.target.lot) : ''}"></div><button class="dk-b p w" id="qtsave">Save target</button>`;
  }
  function bindTarget() { labCat(); const b = $('#qtsave'); if (b) b.onclick = async () => { try { await api('/lab/qc/target', { method: 'PUT', body: { analyte: $('#qta').value, level: parseInt($('#qtl').value, 10) || 1, mean: parseFloat($('#qtm').value), sd: parseFloat($('#qts').value), lot: $('#qtlot').value } }); QC.analyte = $('#qta').value; QC.level = parseInt($('#qtl').value, 10) || 1; VIEWS.quality() } catch (e) { toast(e.message) } } }
  async function addDevice() {
    await labCat();
    const d = sheet(`<h2>Add a machine</h2><div style="display:flex;flex-direction:column;gap:12px"><div><label class="dk-lb" for="dvn">Name</label><input class="dk-in" id="dvn" placeholder="e.g. Biochemistry analyser"></div><div><label class="dk-lb" for="dvm">Model</label><input class="dk-in" id="dvm"></div><div><span class="dk-lb">Tests it runs</span><div class="dk-chips" id="dva">${LCAT.ranges.map(r => `<button class="dk-chip" aria-pressed="false" data-a="${r.analyte}">${E(r.name)}</button>`).join('')}</div></div></div><div style="display:flex;gap:10px;margin-top:18px"><button class="dk-b w" data-x>Cancel</button><button class="dk-b p w" data-ok>Add</button></div>`);
    d.querySelectorAll('[data-a]').forEach(b => b.onclick = () => b.setAttribute('aria-pressed', b.getAttribute('aria-pressed') !== 'true'));
    d.querySelector('[data-x]').onclick = () => d.remove();
    d.querySelector('[data-ok]').onclick = async () => { try { await api('/lab/devices', { method: 'POST', body: { name: $('#dvn').value, model: $('#dvm').value, analytes: [...d.querySelectorAll('[data-a][aria-pressed=true]')].map(b => b.dataset.a) } }); d.remove(); VIEWS.quality() } catch (e) { toast(e.message) } };
  }


  // ========================================================================================= CLINIC
  window.dkCss = css;
  window.dkVitals = (tid, done) => {
    css();
    const d = sheet(`<h2>Vitals</h2><div class="dk-grid2" style="grid-template-columns:repeat(2,minmax(0,1fr))"><div><label class="dk-lb" for="vbp">BP</label><input class="dk-in" id="vbp" placeholder="120/80" inputmode="numeric"></div><div><label class="dk-lb" for="vpu">Pulse</label><input class="dk-in" id="vpu" inputmode="numeric" placeholder="per min"></div><div><label class="dk-lb" for="vte">Temperature</label><input class="dk-in" id="vte" inputmode="decimal" placeholder="°F"></div><div><label class="dk-lb" for="vwe">Weight</label><input class="dk-in" id="vwe" inputmode="decimal" placeholder="kg"></div><div><label class="dk-lb" for="vsp">SpO₂</label><input class="dk-in" id="vsp" inputmode="numeric" placeholder="%"></div></div><div style="display:flex;gap:10px;margin-top:18px"><button class="dk-b w" data-x>Cancel</button><button class="dk-b p w" data-ok>Save</button></div>`);
    const n = id => { const v = $(id).value.trim(); return v === '' ? null : Number(v) };
    d.querySelector('[data-x]').onclick = () => d.remove();
    d.querySelector('[data-ok]').onclick = async () => { try { await api(`/clinic/tokens/${tid}/vitals`, { method: 'POST', body: { bp: $('#vbp').value.trim(), pulse: n('#vpu'), temp: n('#vte'), weight: n('#vwe'), spo2: n('#vsp') } }); d.remove(); done && done() } catch (e) { toast(e.message) } };
  };
  window.dkPaid = async (tid, done) => {
    css();
    let q = { on: false, fee: 0 }; try { q = await api('/clinic/payqr?token=' + encodeURIComponent(tid)) } catch (_) {}
    const opts = [['cash', 'Cash'], ['upi', 'UPI'], ['card', 'Card']].concat(q.on && q.fee ? [['uhqr', 'Urban Health QR']] : []);
    const d = sheet(`<h2>How was the visit paid?</h2><p style="color:#5B6474;margin:0 0 14px;font-size:14.5px">Cash, UPI or card to your counter, or let the patient scan the Urban Health QR. QR money is settled to you with online fees.</p><div class="dk-seg" role="tablist" aria-label="Paid by" style="grid-auto-columns:minmax(0,1fr)">${opts.map(([k, n]) => `<button role="tab" aria-selected="false" data-h="${k}">${n}</button>`).join('')}</div><div style="margin-top:16px"><button class="dk-b w" data-x>Cancel</button></div>`);
    const mark = async how => { try { await api(`/clinic/tokens/${tid}/paid`, { method: 'POST', body: { how } }); d.remove(); done && done() } catch (e) { toast(e.message) } };
    d.querySelector('[data-x]').onclick = () => d.remove();
    d.querySelectorAll('[data-h]').forEach(b => b.onclick = () => {
      if (b.dataset.h !== 'uhqr') return mark(b.dataset.h);
      d.querySelector('h2').textContent = 'Scan to pay ₹' + Number(q.fee).toLocaleString('en-IN');
      d.querySelector('.dk-seg').outerHTML = `<div style="text-align:center"><img src="/api/partner/clinic/tokens/${encodeURIComponent(tid)}/qr.svg" alt="Urban Health UPI QR for ₹${q.fee}" width="240" height="240" style="width:240px;height:240px;border-radius:16px;background:#fff;padding:8px;box-shadow:0 0 0 1px rgba(0,0,0,.08)"><p style="color:#5B6474;font-size:14px;margin:10px 0 0">Any UPI app. Mark it paid once the patient shows the success screen.</p><button class="dk-b p w" data-ok style="margin-top:14px">Paid to Urban Health</button></div>`;
      d.querySelector('[data-ok]').onclick = () => mark('uhqr');
    });
  };
  window.dkClinicToday = async () => {
    let t, al = [], rp = []; try { const [a, b, c] = await Promise.all([api('/clinic/today'), api('/clinic/alerts').catch(() => ({ alerts: [] })), api('/clinic/reports').catch(() => ({ reports: [] }))]); t = a; al = b.alerts; rp = c.reports } catch (e) { shell(ME.store.name, 'Follow-ups', '', `<div class="dk-c" style="padding:30px">${E(e.message)}</div>`); return }
    const k = t.kpi, open = t.open;
    shell(`${ME.store.name} · this week`, 'Follow-ups', `${k.reminded ? `<span class="dk-pl g">${k.reminded} reminded</span>` : ''}${open.length ? `<span class="dk-pl a">${open.length} still to book</span>` : '<span class="dk-pl g">Everyone due has booked</span>'}<button class="dk-b" id="cfadd">Add a follow-up</button>${open.some(x => !x.reminded && x.days >= 0 && x.days <= 3) ? '<button class="dk-b p" id="cfall">Remind those due soon</button>' : ''}`,
      `${al.map(a => `<section class="dk-c" style="padding:22px 24px;margin-bottom:18px;box-shadow:0 0 0 2px #B42318,0 10px 30px rgba(20,24,40,.06)"><div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:center"><div><div class="dk-eb" style="color:#B42318">Critical result · ${E(new Date(a.t * 1000).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }))}</div><h2 style="margin:6px 0 0;font-size:24px;letter-spacing:-.02em">${E(a.member || 'Your patient')}</h2></div><span class="dk-pl r">Critical</span></div>
        <div style="display:flex;gap:10px 24px;flex-wrap:wrap;align-items:baseline;margin-top:12px">${a.values.map(x => `<div><b style="font-size:34px;letter-spacing:-.02em;color:#B42318">${E(fmtV(x.v, 2))}</b> <span style="color:#3D4654">${E(x.unit)} ${E(String(x.name).toLowerCase())}</span>${x.ref ? `<small style="display:block;color:#646D7E;font-size:13px">Reference ${E(x.ref)}</small>` : ''}</div>`).join('')}</div>
        ${a.escalated && !a.mine ? `<div style="margin-top:12px;padding:10px 14px;border-radius:14px;background:#FFF4E0;color:#7A4A00;font-weight:600;font-size:14.5px">Dr ${E(a.doctor)} hasn’t opened this in 15 minutes. Please reach the doctor, or call ${E((a.member || 'the patient').split(' ')[0])}.</div>` : ''}
        <p style="margin:12px 0 0;color:#3D4654;font-size:14.5px;line-height:1.5">${E(a.note)}${a.meds.length ? `<br>On ${a.doctor ? 'Dr ' + E(a.doctor) + '’s' : 'your'} prescription: <b>${E(a.meds.join(', '))}</b>` : ''}</p>
        <div class="dk-chips" style="margin-top:14px">${a.phone ? `<a class="dk-b r sm" href="tel:${E(a.phone)}">Call ${E((a.member || 'patient').split(' ')[0])}</a>` : ''}${a.labPhone ? `<a class="dk-b sm" href="tel:${E(a.labPhone)}">Call ${E(a.lab)}</a>` : ''}${a.mine ? `<button class="dk-b sm" data-arx="${E(a.token)}">Change prescription</button>` : ''}<button class="dk-b q sm" data-acl="${E(a.id)}">Handled</button></div></section>`).join('')}${rp.length ? `<section class="dk-c" style="padding:18px 24px;margin-bottom:18px"><div style="display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap"><h2 style="margin:0;font-size:19px">Reports from labs</h2><span class="dk-note" style="margin:0">On tests your prescriptions asked for · last 14 days</span></div>${rp.map(x => `<div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:12px 0;border-top:1px solid rgba(0,0,0,.07);margin-top:10px"><div style="flex:1 1 220px;min-width:0"><b>${E(x.member || 'Patient')}</b>${x.seen ? '' : ' <span class="dk-pl t">New</span>'}${x.kind === 'critical' ? ' <span class="dk-pl r">Critical</span>' : ''}<span style="display:block;font-size:13.5px;color:#5B6474">${E(x.tests.slice(0, 4).join(', '))} · ${E(x.lab)} · ${E(new Date(x.t * 1000).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }))}</span></div><a class="dk-b sm" href="/api/partner/clinic/reports/${E(x.id)}.pdf" target="_blank" rel="noopener">Open report</a></div>`).join('')}</section>` : ''}<div class="dk-k"><div class="dk-c"><small>Due this week</small><b>${k.due}</b><span>${k.reminded ? `reminders sent to ${k.reminded}` : 'no reminders sent yet'}</span></div>
        <div class="dk-c"><small>Missed last week</small><b>${k.missed}</b><span>${k.rebooked ? `${k.rebooked} already rebooked` : k.missed ? 'not rebooked yet' : 'nobody missed'}</span></div>
        <div class="dk-c"><small>Video visits today</small><b>${k.video}</b><span>${k.nextVideo ? 'next at ' + E(t12(k.nextVideo)) : 'none left today'}</span></div></div>
      <div class="dk-row" style="margin-top:18px"><section class="dk-c dk-main" style="padding:20px 24px;min-height:${open.length ? 300 : 0}px"><h2 style="margin:0;font-size:19px">Still to book</h2>
        ${open.length ? `<div class="dk-tw"><table class="dk-t" style="min-width:720px"><thead><tr><th>Patient</th><th>Why</th><th>Due</th><th>Reminder</th><th class="r">Next step</th></tr></thead><tbody>${open.map(x => `<tr><td><b>${E(x.name)}</b><small>${E(x.doctor ? 'Dr ' + x.doctor : '')}</small></td><td>${E(x.reason || '—')}</td><td>${x.days < 0 ? `<span class="dk-pl r">${E(x.dueDay)}</span>` : E(x.dueDay)}</td><td style="color:#5B6474">${x.reminded ? `Sent ${E(new Date(x.reminded * 1000).toLocaleDateString('en-IN', { weekday: 'short' }))} · ${x.remindedBy === 'whatsapp' ? 'WhatsApp' : x.remindedBy === 'app' ? 'app' : 'from the desk'}` : 'Not yet'}</td>
          <td class="r"><span class="dk-chips" style="justify-content:flex-end">${x.reminded ? `<button class="dk-b sm p" data-cq="${x.id}">Add to today’s queue</button>` : `<button class="dk-b sm" data-cr="${x.id}" ${x.hasPhone || x.app ? '' : 'disabled title="Add a phone number first"'}>Send reminder</button>`}<button class="dk-b q sm" data-cd="${x.id}" aria-label="Mark ${E(x.name)} done">Done</button></span></td></tr>`).join('')}</tbody></table></div>`
          : `<div style="padding:28px 10px 16px;text-align:center;color:#646D7E;font-size:15px">Nobody to chase this week. Follow-ups appear here when a doctor signs a prescription with a next visit.</div>`}</section>
       <div class="dk-side" style="display:flex;flex-direction:column;gap:16px">
        <div class="dk-c" style="padding:22px"><div style="display:flex;justify-content:space-between;gap:8px;align-items:center"><h2 style="margin:0;font-size:19px">Next video visit</h2>${t.video ? `<span class="dk-pl t">${E(t12(t.video.time))}</span>` : ''}</div>
          ${t.video ? `<div style="font-size:15px;margin-top:10px"><b>${E(t.video.name)}</b>${t.video.why ? ' · ' + E(t.video.why) : ''}</div><button class="dk-b p w" id="cfvid" style="margin-top:14px">Start video${t.video.doctor ? ' with ' + E(t.video.doctor) : ''}</button>` : '<p style="color:#5B6474;margin:10px 0 0">None left today.</p>'}</div>
        <div class="dk-c" style="padding:22px" id="cfcl"></div></div></div>`);
    /* cashless papers are the front desk's work: a doctor's Today keeps to patients */
    if (ME.user.role === 'doctor') { const x = $('#cfcl'); if (x) x.remove() } else drawClaims(t.claims);
    al.filter(a => !a.seen).forEach(a => api(`/clinic/alerts/${a.id}/seen`, { method: 'POST' }).catch(() => {}));
    document.querySelectorAll('[data-arx]').forEach(b => b.onclick = () => openVisit(b.dataset.arx));
    document.querySelectorAll('[data-acl]').forEach(b => b.onclick = async () => { if (!await uhConfirm('Mark this critical result handled? It leaves Today.')) return; try { await api(`/clinic/alerts/${b.dataset.acl}/close`, { method: 'POST' }); dkClinicToday() } catch (e) { toast(e.message) } });
    const bind = (sel, fn) => document.querySelectorAll(sel).forEach(b => b.onclick = () => fn(b));
    bind('[data-cr]', async b => { b.disabled = true; try { const r = await api(`/clinic/follows/${b.dataset.cr}/remind`, { method: 'POST' }); if (r.link) window.open(r.link, '_blank', 'noopener'); else toast(r.how === 'whatsapp' ? 'Sent on WhatsApp' : 'Sent to their app'); dkClinicToday() } catch (e) { toast(e.message); b.disabled = false } });
    bind('[data-cq]', async b => { b.disabled = true; try { const r = await api(`/clinic/follows/${b.dataset.cq}/queue`, { method: 'POST' }); toast(`Token ${r.token}`); dkClinicToday() } catch (e) { toast(e.message); b.disabled = false } });
    bind('[data-cd]', async b => { try { await api(`/clinic/follows/${b.dataset.cd}/close`, { method: 'POST', body: { how: 'done' } }); dkClinicToday() } catch (e) { toast(e.message) } });
    const all = $('#cfall'); if (all) all.onclick = async () => { all.disabled = true; try { const r = await api('/clinic/follows/remind-due', { method: 'POST' }); toast(`${r.sent} sent${r.links.length ? `, ${r.links.length} to send from your phone` : ''}`); r.links.slice(0, 5).forEach(l => window.open(l.link, '_blank', 'noopener')); dkClinicToday() } catch (e) { toast(e.message); all.disabled = false } };
    $('#cfadd').onclick = addFollow;
    const vb = $('#cfvid'); if (vb) vb.onclick = () => { view = 'consults'; render() };
  };
  const t12 = t => { if (!t) return ''; const [h, m] = String(t).split(':').map(Number); return `${h % 12 || 12}:${String(m || 0).padStart(2, '0')} ${h < 12 ? 'am' : 'pm'}` };
  function drawClaims(cl) {
    const el = $('#cfcl'), c = cl[0];
    el.innerHTML = `<div style="display:flex;justify-content:space-between;gap:8px;align-items:center"><h2 style="margin:0;font-size:19px">Cashless claim</h2>${c ? `<span class="dk-pl ${c.have === c.need ? 'g' : 'a'}">${c.have} of ${c.need} papers</span>` : ''}</div>
      ${c ? `<div style="font-size:15px;margin-top:10px"><b>${E(c.name)}</b>${c.what ? ' · ' + E(c.what) : ''}${c.insurer ? ' · ' + E(c.insurer) : ''}</div>
        <div style="display:flex;flex-direction:column;gap:8px;margin-top:12px;font-size:14px">${c.docs.map(d => `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px"><span>${E(d.label)}</span><button class="dk-ck" role="checkbox" aria-checked="${d.have}" aria-label="${E(d.label)} received" data-dl="${E(d.label)}">${d.have ? CHECK : ''}</button></div>`).join('')}</div>
        ${c.have < c.need ? `<button class="dk-b w" id="clask" style="margin-top:14px" ${c.app || c.hasPhone ? '' : 'disabled'}>Ask ${E(c.name.split(' ')[0])} for the ${E((c.docs.find(d => !d.have) || {}).label || '').toLowerCase()}</button>` : `<button class="dk-b p w" id="clsent" style="margin-top:14px">Mark sent to the insurer</button>`}` : '<p style="color:#5B6474;margin:10px 0 0">No claims waiting for papers.</p>'}
      <button class="dk-b q sm" id="clnew" style="margin-top:10px">New claim</button>`;
    if (c) {
      el.querySelectorAll('[data-dl]').forEach(b => b.onclick = async () => { try { const r = await api(`/clinic/claims/${c.id}/doc`, { method: 'POST', body: { label: b.dataset.dl, have: b.getAttribute('aria-checked') !== 'true' } }); cl[0] = r.claim; drawClaims(cl) } catch (e) { toast(e.message) } });
      const a = $('#clask'); if (a) a.onclick = async () => { try { const r = await api(`/clinic/claims/${c.id}/ask`, { method: 'POST', body: { label: (c.docs.find(d => !d.have) || {}).label } }); if (r.link) window.open(r.link, '_blank', 'noopener'); else toast('Asked') } catch (e) { toast(e.message) } };
      const sb = $('#clsent'); if (sb) sb.onclick = async () => { try { await api(`/clinic/claims/${c.id}/status`, { method: 'POST', body: { status: 'sent' } }); dkClinicToday() } catch (e) { toast(e.message) } };
    }
    $('#clnew').onclick = () => {
      const d = sheet(`<h2>New cashless claim</h2><div style="display:flex;flex-direction:column;gap:12px"><div class="dk-grid2"><div><label class="dk-lb" for="cln">Patient</label><input class="dk-in" id="cln"></div><div><label class="dk-lb" for="clp">Phone</label><input class="dk-in" id="clp" inputmode="tel"></div></div><div class="dk-grid2"><div><label class="dk-lb" for="cli">Insurer</label><input class="dk-in" id="cli"></div><div><label class="dk-lb" for="clw">For</label><input class="dk-in" id="clw" placeholder="e.g. Knee MRI and consult"></div></div><div><label class="dk-lb" for="cld">Papers needed (one per line)</label><textarea class="dk-in" id="cld" rows="4" style="padding:12px 16px;min-height:110px">Policy card and ID\nDoctor’s note and estimate\nReports for this visit</textarea></div></div><div style="display:flex;gap:10px;margin-top:18px"><button class="dk-b w" data-x>Cancel</button><button class="dk-b p w" data-ok>Create</button></div>`);
      d.querySelector('[data-x]').onclick = () => d.remove();
      d.querySelector('[data-ok]').onclick = async () => { try { await api('/clinic/claims', { method: 'POST', body: { name: $('#cln').value, phone: $('#clp').value, insurer: $('#cli').value, what: $('#clw').value, docs: $('#cld').value.split('\n') } }); d.remove(); dkClinicToday() } catch (e) { toast(e.message) } };
    };
  }
  async function addFollow() {
    let docs = []; try { docs = (await api('/doctors')).doctors } catch (e) {}
    const d = sheet(`<h2>Add a follow-up</h2><div style="display:flex;flex-direction:column;gap:12px"><div class="dk-grid2"><div><label class="dk-lb" for="fn">Patient</label><input class="dk-in" id="fn"></div><div><label class="dk-lb" for="fp">Phone</label><input class="dk-in" id="fp" inputmode="tel"></div></div><div class="dk-grid2"><div><label class="dk-lb" for="fdoc">Doctor</label><select class="dk-in" id="fdoc">${docs.map(x => `<option value="${E(x.id)}" ${ME.user.id === x.id ? 'selected' : ''}>${E(x.name)}</option>`).join('')}</select></div><div><label class="dk-lb" for="fdue">See again by</label><input class="dk-in" id="fdue" type="date"></div></div><div><label class="dk-lb" for="fr">Why</label><input class="dk-in" id="fr"></div></div><div style="display:flex;gap:10px;margin-top:18px"><button class="dk-b w" data-x>Cancel</button><button class="dk-b p w" data-ok>Add</button></div>`);
    d.querySelector('[data-x]').onclick = () => d.remove();
    d.querySelector('[data-ok]').onclick = async () => { try { await api('/clinic/follows', { method: 'POST', body: { name: $('#fn').value, phone: $('#fp').value, doctorId: $('#fdoc').value, due: $('#fdue').value, reason: $('#fr').value } }); d.remove(); dkClinicToday() } catch (e) { toast(e.message) } };
  }



  // ========================================================================================= PLAN
  const PLN = { listed: 'Listed', daily: 'Pro', group: 'Enterprise' };
  VIEWS.plan = async () => {
    /* Plan & billing (11 Dec 2026): Urban Health is free for families and partners subscribe. The owner sees what they are on,
       how long the trial or paid time runs, the commission (with the launch offer's 0%), picks monthly or yearly and pays
       here; every payment is a GST invoice to download. Staff see the plan but cannot change it. */
    css();
    $('#main').innerHTML = `<div class="dk"><div class="dk-h"><div><div class="dk-eb">Business · plan and billing</div><h1>Plan &amp; billing</h1></div></div><div class="dk-sk" style="height:460px"></div></div>`;
    let b; try { b = await api('/billing') } catch (e) { $('#main').querySelector('.dk-sk').outerHTML = `<div class="dk-c" style="padding:22px">${E(e.message)}</div>`; return }
    if (view !== 'plan') return;
    window.__bill = b; window.__billAt = Date.now();
    const k = ME.store.kind, PB = window.__planPer || (b.period === 'year' && b.plan !== 'listed' ? 'year' : 'month'), BR = Math.max(2, window.__planBr || b.branches || 2);
    const rs = n => '₹' + Number(n || 0).toLocaleString('en-IN');
    const day = t => t ? new Date(t * 1000).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : '';
    const gst = b.prices.gstIncluded ? 'incl. GST' : '+ GST';
    const run = { pharmacy: ['Run the whole counter here', 'Counter bills and returns', 'Stock, expiry and purchases', 'GST, H1 register and reports'], lab: ['Run the whole lab here', 'Walk-ins and barcoded samples', 'Results, sign-off and PDF reports', 'Quality control and devices'], hospital: ['Run the whole OPD here', 'Tokens, queue, hall TV and kiosk', 'OP booking, doctors and follow-ups', 'Insurance claim files'], bloodbank: ['Run the blood bank here', 'Requests, stock and cross-match', 'Donors and camps', 'Reports'] }[k] || ['Run your daily work here', 'Pro tools', 'Reports', 'Team'];
    const per = PB === 'year' ? 'year' : 'month', pd = b.prices.daily, br = b.prices.branch;
    const groupBase = (per === 'year' ? pd.year : pd.month) + (per === 'year' ? br.year : br.month) * (BR - 1);
    const st = b.status, cur = b.plan;
    const pill = { trial: `<span class="dk-pl t">Free trial · ${b.daysLeft} day${b.daysLeft === 1 ? '' : 's'} left</span>`, active: `<span class="dk-pl g">${E(b.name)} · paid</span>`, grace: '<span class="dk-pl a">Renew now</span>', lapsed: '<span class="dk-pl r">Pro tools paused</span>', free: '<span class="dk-pl n">Listed · free</span>' }[st] || '';
    const lead = {
      trial: `<b>Your free trial runs until ${day(b.runsUntil)}.</b> Everything in ${E(b.name)} is on. Choose monthly or yearly any time before then; paying early never loses trial days.`,
      active: b.cancelAtEnd ? `<b>${E(b.name)} is paid until ${day(b.paidUntil)},</b> then you move to Listed as you asked.` : `<b>${E(b.name)} is paid until ${day(b.paidUntil)}</b> (${b.period === 'year' ? 'yearly' : 'monthly'}). Pay again any time to add another ${b.period === 'year' ? 'year' : 'month'}.`,
      grace: `<b>Your ${E(b.name)} time ended on ${day(b.runsUntil)}.</b> Renew within ${b.graceDays} days of that to keep billing, queue and reports running. Orders from the app keep coming either way.`,
      lapsed: `<b>The Pro tools are paused.</b> Your bills, stock and reports are safe; renew to use them again. Orders and bookings from the app keep coming on Listed.`,
      free: `<b>You are on Listed.</b> Families can order and book from you in the app. Add Pro to run your whole ${k === 'pharmacy' ? 'counter' : k === 'lab' ? 'lab' : 'desk'} here.` }[st];
    const com = b.agreedCommission != null ? `Your agreed rate: <b>${b.commission}%</b> on orders the app brings.` : b.commissionFreeUntil ? `<b>0% commission until ${day(b.commissionFreeUntil)}</b> (launch offer), then ${b.prices.platformCommission}% on orders the app brings.` : `<b>${b.commission}%</b> on orders the app brings.`;
    const owner = b.owner;
    const btn = (id, label, cls) => owner ? `<button class="dk-b ${cls || ''} w" data-go="${id}">${label}</button>` : '<div style="font-size:13.5px;color:#646D7E">Only the owner can change the plan or pay.</div>';
    const priceBlock = (amt, unit, note) => `<div><b style="font-size:34px;letter-spacing:-.02em">${rs(amt)}</b><span style="color:#5B6474"> / ${unit}</span></div><div style="font-size:13px;color:#646D7E;margin-top:-4px">${note}</div>`;
    const yearSave = Math.max(0, pd.month * 12 - pd.year);
    const cards = [
      ['listed', 'Orders from the app', `<div><b style="font-size:34px;letter-spacing:-.02em">Free</b></div><div style="font-size:13px;color:#646D7E;margin-top:-4px">${b.commissionFreeUntil ? '0% now, then ' : ''}${b.prices.platformCommission}% on app orders only</div>`,
        ['Orders, bookings and messages from families', 'Earnings and monthly payouts', 'Nothing on walk-ins or your own customers'],
        cur === 'listed' ? '' : (b.cancelAtEnd ? `<button class="dk-b w" data-go="resume">Keep ${E(b.name)}</button>` : btn('listed', 'Move to Listed', ''))],
      ['daily', run[0], priceBlock(per === 'year' ? pd.year : pd.month, per, per === 'year' ? `${gst} · about two months free` : `${gst} · or ${rs(pd.year)} a year`),
        ['Everything in Listed', run[1], run[2], run[3], 'Staff logins with their own roles'],
        btn('daily', cur === 'daily' && st !== 'free' ? (st === 'trial' ? `Pay ${per === 'year' ? 'yearly' : 'monthly'} · keep trial days` : `Pay ${per === 'year' ? 'a year' : 'a month'}`) : 'Choose Pro', 'p')],
      ['group', 'More than one branch', priceBlock(groupBase, per, `${gst} · ${BR} branches · ${rs(per === 'year' ? br.year : br.month)} each after the first`),
        ['Everything in Pro, at every branch', 'Every branch in one place', 'One report across branches', 'Unlimited people and roles'],
        owner ? `<div style="display:flex;align-items:center;gap:10px;margin-bottom:8px"><span style="font-size:14px;color:#3D4654;flex:1">Branches</span><button class="dk-b sm" data-br="-1" aria-label="One fewer">−</button><b class="num" style="min-width:24px;text-align:center">${BR}</b><button class="dk-b sm" data-br="1" aria-label="One more">+</button></div>` + btn('group', cur === 'group' && st !== 'free' ? 'Pay for Enterprise' : 'Choose Enterprise', '') : btn('group', '', '')]];
    const invoices = b.invoices.filter(i => i.status === 'paid');
    const pend = b.invoices.filter(i => i.status === 'pending');
    $('#main').innerHTML = `<div class="dk"><div class="dk-h"><div><div class="dk-eb">Business · plan and billing</div><h1>Plan &amp; billing</h1></div><div class="dk-chips">${pill}</div></div>
      ${b.verified ? '' : `<div class="dk-ai" style="margin-bottom:14px"><i aria-hidden="true">✦</i><span style="flex:1 1 260px"><b>Families can't see you yet.</b> Our team is checking your licence, usually within 2 working days. You can use everything here meanwhile.</span></div>`}
      <div class="dk-c" style="padding:22px 24px;margin-bottom:16px;display:flex;gap:18px;flex-wrap:wrap;align-items:center"><div style="flex:1 1 380px;font-size:15.5px;line-height:1.5;color:#3D4654">${lead}<div style="margin-top:8px;font-size:14.5px;color:#5B6474">Commission: ${com} Walk-ins and your own customers: nothing.</div></div>
        <div class="seg" role="tablist" aria-label="Billing period" style="display:inline-flex;background:#EEF0F4;border-radius:12px;padding:4px;gap:4px"><button role="tab" data-per="month" class="${per === 'month' ? 'on' : ''}" style="height:36px;padding:0 16px;border:0;border-radius:9px;font-weight:600;${per === 'month' ? 'background:#fff;box-shadow:0 1px 2px rgba(11,18,32,.08)' : 'background:none;color:#5B6474'}">Monthly</button><button role="tab" data-per="year" class="${per === 'year' ? 'on' : ''}" style="height:36px;padding:0 16px;border:0;border-radius:9px;font-weight:600;${per === 'year' ? 'background:#fff;box-shadow:0 1px 2px rgba(11,18,32,.08)' : 'background:none;color:#5B6474'}">Yearly${yearSave ? ` <span style="color:#116634;font-size:12.5px">save ${rs(yearSave)}</span>` : ''}</button></div></div>
      ${pend.length ? `<div class="dk-ai" style="margin-bottom:14px;background:#FFF4E0"><i aria-hidden="true" style="color:#8A4B00">₹</i><span style="flex:1 1 260px;color:#6B3A00">Payment of <b>${rs(pend[0].total)}</b> for ${E(pend[0].name)} (${pend[0].period === 'year' ? 'yearly' : 'monthly'}) is waiting. Our partner team will send you a payment link.</span></div>` : ''}
      <div class="dk-pg">${cards.map(([id, sub, pr, li, act]) => { const on = id === cur && st !== 'free' || (id === 'listed' && st === 'free'); return `<div class="dk-c" style="padding:24px;display:flex;flex-direction:column;gap:12px;${on ? 'box-shadow:0 0 0 2px #1D5BD8,0 10px 30px rgba(20,24,40,.06)' : ''}"><div style="display:flex;justify-content:space-between;align-items:center;gap:8px"><b style="font-size:22px">${PLN[id]}</b>${on ? '<span class="dk-pl t">Your plan</span>' : id === 'daily' && cur === 'listed' ? '<span class="dk-pl g">Most chosen</span>' : ''}</div><div style="color:#5B6474;font-size:14.5px">${E(sub)}</div>${pr}<ul style="margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:8px;flex:1">${li.map(x => `<li style="display:flex;gap:10px;font-size:15px;line-height:1.4"><span style="color:#116634;font-weight:800" aria-hidden="true">✓</span><span>${E(x)}</span></li>`).join('')}</ul>${act}</div>` }).join('')}</div>
      <div class="dk-row" style="margin-top:20px"><div class="dk-c dk-main" style="padding:22px 24px"><b style="font-size:20px">Invoices</b>${invoices.length ? `<div style="margin-top:10px">${invoices.map(i => `<div style="display:flex;align-items:center;gap:14px;padding:12px 0;border-top:1px solid #EEF0F4"><span style="width:40px;height:40px;border-radius:12px;background:#E8EFFD;color:#1D4FB8;display:grid;place-items:center;font-weight:700;flex:none" aria-hidden="true">₹</span><div style="flex:1;min-width:0"><b>${E(i.name)} · ${i.period === 'year' ? '1 year' : '1 month'}${i.plan === 'group' ? ` · ${i.branches} branches` : ''}</b><div style="font-size:13.5px;color:#646D7E">${E(i.number)} · ${day(i.from)} to ${day(i.to)}</div></div><b class="num">${rs(i.total)}</b><a class="dk-b sm" href="/api/partner/billing/invoices/${encodeURIComponent(i.id)}" target="_blank" rel="noopener">Invoice</a></div>`).join('')}</div>` : `<div style="display:flex;align-items:center;gap:14px;padding:18px 0 4px"><span style="width:44px;height:44px;border-radius:50%;background:#F1F3F7;display:inline-flex;align-items:center;justify-content:center;flex:none" aria-hidden="true">₹</span><span style="color:#5B6474;font-size:15px;line-height:1.45">No invoices yet. Each payment's GST invoice will be here to download.</span></div>`}</div>
      <div class="dk-c dk-side" style="padding:22px 24px;font-size:15px;line-height:1.5;color:#3D4654"><b style="display:block;font-size:20px;color:#0B1220;margin-bottom:8px">Your data stays yours</b>Cancel any time: you keep what you paid for until it ends. Download every bill, stock list and report from ${k === 'pharmacy' ? 'Records' : 'Reports'} whenever you like. Free for families, always.</div></div></div>`;
    $('#main').querySelectorAll('[data-per]').forEach(x => x.onclick = () => { window.__planPer = x.dataset.per; VIEWS.plan() });
    $('#main').querySelectorAll('[data-br]').forEach(x => x.onclick = () => { window.__planBr = Math.max(2, Math.min(200, BR + +x.dataset.br)); VIEWS.plan() });
    $('#main').querySelectorAll('[data-go]').forEach(x => x.onclick = async () => {
      const go = x.dataset.go;
      try {
        if (go === 'resume') { await api('/billing/resume', { method: 'POST' }); toast('You stay on ' + b.name); return VIEWS.plan() }
        if (go === 'listed') {
          if (!await uhConfirm(b.paidUntil && b.paidUntil * 1000 > Date.now() ? `Move to Listed when your paid time ends on ${day(b.paidUntil)}? Nothing is refunded; you keep ${b.name} until then.` : 'Move to Listed now? The Pro tools stop; orders from the app keep coming.')) return;
          const r = await api('/billing/plan', { method: 'POST', body: { plan: 'listed' } }); toast(r.message); return VIEWS.plan()
        }
        const q = go === 'group' ? { base: groupBase } : { base: per === 'year' ? pd.year : pd.month };
        if (!await uhConfirm(`${PLN[go]}${go === 'group' ? ` for ${BR} branches` : ''}, ${per === 'year' ? 'yearly' : 'monthly'}: ${rs(q.base)} ${gst}.${st === 'trial' ? ' It starts when your trial ends, so you lose no trial days.' : ''}`)) return;
        x.disabled = true;
        const r = await api('/billing/checkout', { method: 'POST', body: { plan: go, period: per, branches: go === 'group' ? BR : 1 } });
        if (r.action === 'done') { toast('Plan updated · invoice ' + (r.invoice.number || '')); return VIEWS.plan() }
        if (r.action === 'manual') { toast(r.message); return VIEWS.plan() }
        await new Promise((ok, no) => { if (window.Razorpay) return ok(); const sc = document.createElement('script'); sc.src = 'https://checkout.razorpay.com/v1/checkout.js'; sc.onload = ok; sc.onerror = () => no(new Error('Could not open the payment page. Check your connection.')); document.head.append(sc) });
        const rz = new window.Razorpay({ key: r.keyId, order_id: r.orderId, amount: r.amount, currency: r.currency || 'INR', name: 'Urban Health', description: `${PLN[go]} plan · ${per === 'year' ? '1 year' : '1 month'}`,
          prefill: { name: r.name || '', email: r.email || '', contact: r.phone || '' }, theme: { color: '#1D5BD8' },
          handler: async p => { try { const c = await api('/billing/confirm', { method: 'POST', body: { invoice: r.invoice, orderId: p.razorpay_order_id, paymentId: p.razorpay_payment_id, signature: p.razorpay_signature } }); toast('Paid · invoice ' + c.invoice.number); VIEWS.plan() } catch (e) { toast(e.message) } },
          modal: { ondismiss: () => { x.disabled = false } } });
        rz.open();
      } catch (e) { toast(e.message); x.disabled = false }
    });
  };

  // ----------------------------------------------------------------------------------------- Team (shops and clinics): everyone, roles, branches
  const RN = { owner: 'Owner', manager: 'Manager', pharmacist: 'Pharmacist', staff: { pharmacy: 'Counter', lab: 'Front desk', hospital: 'Front desk' }, delivery: 'Delivery', tech: 'Technician', doctor: 'Doctor', pathologist: 'Pathologist' };
  const RCAN = { owner: 'Everything, money and the team', manager: 'Bills, stock, purchases and money; not the team', pharmacist: 'Bills, prescriptions and stock', staff: { pharmacy: 'Bills only; discounts up to 10%', lab: 'Walk-ins and payments', hospital: 'Tokens, vitals, paid and follow-ups' }, delivery: 'Orders to take out; marks them out and delivered', tech: 'Home collections given to them', doctor: 'Their own queue, consults and prescriptions', pathologist: 'Signs reports and critical calls' };
  const rv = (m, r) => { const x = m[r]; return x && typeof x === 'object' ? (x[ME.store.kind] || '') : (x || r) };
  const INV = { pharmacy: [['pharmacist', 'Pharmacist'], ['staff', 'Counter'], ['delivery', 'Delivery']], hospital: [['staff', 'Front desk']], lab: [['staff', 'Front desk']] };
  const TM = { br: 'all' };
  const lastIn = t => { if (!t) return 'Not yet'; const d = Date.now() / 1000 - t; if (d < 600) return 'Now'; const x = new Date(t * 1000); return d < 86400 && x.getDate() === new Date().getDate() ? x.toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' }) : x.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }) };
  const teamOld = VIEWS.team;
  VIEWS.team = async () => {
    if (ME.store.kind === 'lab' || !own()) return teamOld();
    const isO = ME.user.role === 'owner';
    shell(`${ME.store.name} · team`, 'Team', `<span class="dk-pl n" style="visibility:hidden">·</span>`, `<div id="dktm"><div class="dk-c dk-sk" style="height:380px"></div></div>`);
    let p, b; try { [p, b] = await Promise.all([api('/people'), isO ? api('/branches').catch(() => ({ branches: [] })) : { branches: [] }]) } catch (e) { $('#dktm').innerHTML = `<div class="dk-c" style="padding:30px;color:#646D7E">${E(e.message)}</div>`; return }
    if (view !== 'team') return;
    const multi = p.branches > 1, rows = p.people.filter(x => TM.br === 'all' || x.branch === TM.br), brs = [...new Set(p.people.map(x => x.branch))];
    const hr = $('#dkhr'); if (hr) hr.innerHTML = `<span class="dk-pl n">${p.people.length} ${p.people.length === 1 ? 'person' : 'people'}${multi ? ' · ' + p.branches + ' branches' : ''}</span>`;
    const canAct = x => isO && !x.you && ['pharmacist', 'staff', 'delivery', 'tech'].includes(x.role);
    $('#dktm').innerHTML = `<div class="dk-c" style="padding:20px 24px"><div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">${multi && brs.length > 1 ? `<div class="dk-seg" role="tablist" aria-label="Branch">${[['all', 'All branches']].concat(brs.map(x => [x, x])).map(([k, n]) => `<button role="tab" aria-selected="${TM.br === k}" data-tb="${E(k)}">${E(n)}</button>`).join('')}</div>` : '<b style="font-size:20px">Everyone</b>'}<span style="flex:1"></span><button class="dk-b q sm" data-v2="activity">Activity ›</button>${isO ? '<button class="dk-b p sm" id="dkinv">Invite someone</button>' : ''}</div>
      <div class="dk-tw" style="margin-top:10px"><table class="dk-t"><thead><tr><th>Person</th><th>Role</th>${multi ? '<th>Branch</th>' : ''}<th>Can</th><th>Last in</th><th></th></tr></thead><tbody>${rows.map(x => `<tr><td><b>${E(x.name)}</b>${x.you ? ' <span class="dk-pl n">You</span>' : ''}${x.regNo ? `<small>Reg. ${E(x.regNo)}</small>` : ''}${!x.active ? '<small style="color:#B42318">Sign-in turned off</small>' : x.invited ? '<small style="color:#8A4B00">Invite sent · not set up yet</small>' : ''}</td><td>${E(rv(RN, x.role))}</td>${multi ? `<td>${E(x.branch)}</td>` : ''}<td style="color:#3D4654">${E(rv(RCAN, x.role))}</td><td>${E(lastIn(x.lastIn))}</td><td style="text-align:right">${canAct(x) ? `<button class="dk-b q sm" data-off="${E(x.id)}" data-on="${x.active ? 0 : 1}">${x.active ? 'Turn off' : 'Turn on'}</button>` : ''}</td></tr>`).join('')}</tbody></table></div>
      <div class="dk-ai" style="margin-top:14px"><i aria-hidden="true">✦</i><span style="flex:1 1 220px">Every bill, discount and stock change shows who did it and when. Check any day in Activity.</span></div></div>
      <div id="dkbr2"></div>`;
    $('#dktm').querySelectorAll('[data-tb]').forEach(x => x.onclick = () => { TM.br = x.dataset.tb; VIEWS.team() });
    $('#dktm').querySelectorAll('[data-v2]').forEach(x => x.onclick = () => { view = x.dataset.v2; render() });
    $('#dktm').querySelectorAll('[data-off]').forEach(x => x.onclick = async () => { const on = x.dataset.on === '1'; if (!on && !await uhConfirm('Turn off this person’s sign-in? They can’t sign in until you turn it back on.')) return; x.disabled = true; try { await api(`/techs/${x.dataset.off}/active`, { method: 'POST', body: { active: on } }); VIEWS.team() } catch (e) { toast(e.message); x.disabled = false } });
    const inv = $('#dkinv'); if (inv) inv.onclick = invite;
    const br = (b.branches || []);
    if (br.length) $('#dkbr2').outerHTML = `<div class="dk-c" style="padding:20px 24px;margin-top:20px"><b style="font-size:20px">Branches</b>${br.map(x => `<div style="display:flex;gap:10px;flex-wrap:wrap;justify-content:space-between;padding:13px 0;border-top:1px solid rgba(0,0,0,.07);margin-top:8px"><div><b>${E(x.name)}</b>${x.here ? ' <span class="dk-pl t">Here</span>' : ''}<small style="display:block;color:#5B6474;font-size:13.5px">${E(x.area || '')}</small></div><span style="font-weight:600">Today ₹${x.total.toLocaleString('en-IN')} · ${x.bills} bill${x.bills === 1 ? '' : 's'}</span></div>`).join('')}${ME.store.kind === 'pharmacy' ? '<p class="dk-note" style="margin:8px 0 0">To move strips to a branch, open Stock and tap the medicine’s name.</p>' : ''}</div>`;
  };
  function invite() {
    const ro = INV[ME.store.kind] || [];
    const d = sheet(`<h2>Invite someone</h2><p class="dk-note" style="margin:0 0 14px">They get a one-time link by SMS to set their own password. Nobody else sees it.</p>
      <label class="dk-lb" for="dkir">Role</label><select class="dk-in" id="dkir">${ro.map(([k, n]) => `<option value="${k}">${n} · ${E(rv(RCAN, k))}</option>`).join('')}</select>
      <label class="dk-lb" for="dkin" style="margin-top:12px">Full name</label><input class="dk-in" id="dkin" autocomplete="off">
      <label class="dk-lb" for="dkip" style="margin-top:12px">Mobile number</label><input class="dk-in" id="dkip" inputmode="tel" placeholder="10 digits">
      <div id="dkirg" ${ro[0] && ro[0][0] === 'pharmacist' ? '' : 'hidden'}><label class="dk-lb" for="dkireg" style="margin-top:12px">Pharmacy Council registration no.</label><input class="dk-in" id="dkireg" autocomplete="off"></div>
      <div style="display:flex;gap:10px;margin-top:18px"><button class="dk-b w" data-x>Cancel</button><button class="dk-b p w" data-ok>Send invite</button></div>`);
    d.querySelector('#dkir').onchange = e => { d.querySelector('#dkirg').hidden = e.target.value !== 'pharmacist' };
    d.querySelector('[data-x]').onclick = () => d.remove();
    d.querySelector('[data-ok]').onclick = async e => { e.target.disabled = true; try { const r = await api('/techs', { method: 'POST', body: { role: d.querySelector('#dkir').value, name: d.querySelector('#dkin').value, phone: d.querySelector('#dkip').value, regNo: (d.querySelector('#dkireg') || {}).value || '' } }); d.remove(); toast(r.sentTo ? 'Invite sent' : 'Added · share the sign-in link'); VIEWS.team() } catch (x) { toast(x.message); e.target.disabled = false } };
  }

  // ========================================================================================= TEAM: roles + branches
  const ROLES = {
    pharmacy: [['Owner', 'Everything, money and the team'], ['Manager', 'Bills, stock, purchases and money; not the team'], ['Pharmacist', 'Bills, prescriptions and stock'], ['Counter', 'Bills only; discounts up to 10%']],
    lab: [['Owner', 'Everything, money and the team'], ['Pathologist', 'Signs reports and critical calls'], ['Technician', 'Walk-ins, samples, results and controls'], ['Collector', 'Home collections given to them']],
    hospital: [['Owner', 'Everything, money and the team'], ['Doctor', 'Their own queue, consults and prescriptions'], ['Front desk', 'Tokens, vitals, paid and follow-ups']]};
  window.dkTeamExtra = async () => {
    css(); const m = $('#main'); if (!m || m.querySelector('#dktx')) return;
    const w = document.createElement('div'); w.id = 'dktx'; w.className = 'dk'; w.style.cssText = 'padding-bottom:0;margin-top:20px';
    const rl = ROLES[ME.store.kind] || ROLES.pharmacy;
    w.innerHTML = `<div class="dk-row"><div class="dk-c dk-main" style="padding:22px 24px"><b style="font-size:20px">Who can do what</b><div style="margin-top:6px">${rl.map(([n, d]) => `<div style="display:flex;gap:2px 16px;padding:13px 0;border-top:1px solid rgba(0,0,0,.07);flex-wrap:wrap"><b style="flex:0 0 130px">${E(n)}</b><span style="flex:1 1 200px;color:#3D4654">${E(d)}</span></div>`).join('')}</div><div class="dk-ai" style="margin-top:14px"><i aria-hidden="true">✦</i><span style="flex:1 1 220px">Every bill, discount and change shows who did it and when.</span></div></div><div class="dk-side" id="dkbr"></div></div>`;
    m.appendChild(w); const tl = $('#tl'); if (tl) tl.classList.add('dk-team-tl');
    if (ME.user.role !== 'owner') { $('#dkbr').remove(); return }
    let r; try { r = await api('/branches') } catch (e) { r = { branches: [] } }
    const el = $('#dkbr'); if (!el) return;
    if (!r.branches.length) { el.remove(); return }
    el.className = 'dk-c dk-side'; el.style.padding = '22px 24px';
    el.innerHTML = `<b style="font-size:20px">Branches</b>${r.branches.map(b => `<div style="padding:13px 0;border-top:1px solid rgba(0,0,0,.07);margin-top:8px"><div style="display:flex;justify-content:space-between;gap:10px"><b>${E(b.name)}</b>${b.here ? '<span class="dk-pl t">Here</span>' : ''}</div><small style="display:block;color:#5B6474;font-size:13.5px;margin-top:2px">${E(b.area || '')}${b.area ? ' · ' : ''}today ₹${b.total.toLocaleString('en-IN')} · ${b.bills} bill${b.bills === 1 ? '' : 's'}</small></div>`).join('')}<div style="font-size:13px;color:#646D7E;margin-top:8px">To move strips to a branch, open Stock and tap the medicine’s name.</div>`;
  };

  // ========================================================================================= ASK
  const AS = { msgs: null, sug: null, busy: false };
  const asKey = () => 'uh-ask-' + SID();
  function asLoad() { if (AS.msgs) return; try { AS.msgs = JSON.parse(sessionStorage.getItem(asKey()) || '[]') } catch (e) { AS.msgs = [] } }
  function asSave() { try { sessionStorage.setItem(asKey(), JSON.stringify(AS.msgs.slice(-30))) } catch (e) {} }
  function askCss() {
    if (document.getElementById('dkaskcss')) return;
    const st = document.createElement('style'); st.id = 'dkaskcss';
    st.textContent = `.dkai{display:inline-flex;align-items:center;justify-content:center;gap:6px;min-height:44px;padding:0 18px;border-radius:999px;border:0;background:#E8EFFD;color:#1A4FC4;font:700 15px inherit;font-family:inherit;cursor:pointer;white-space:nowrap;flex:none}
.dkai[aria-expanded=true]{background:#1D5BD8;color:#fff}
.dk-askp{position:fixed;top:12px;right:12px;bottom:12px;width:min(440px,calc(100% - 24px));background:#fff;border-radius:28px;box-shadow:0 24px 60px rgba(20,24,40,.22);display:flex;flex-direction:column;overflow:hidden;z-index:90;color:#0B1220;transform:translateX(0);transition:transform .28s cubic-bezier(.2,.8,.2,1),opacity .2s}
.dk-askp.off{transform:translateX(110%);opacity:0;pointer-events:none}
.dk-askp .hd{display:flex;align-items:center;gap:10px;padding:18px 18px 12px}
.dk-askp .bd{flex:1;overflow-y:auto;padding:8px 18px 12px;display:flex;flex-direction:column;gap:12px;overscroll-behavior:contain}
.dk-askp .uq{align-self:flex-end;max-width:84%;background:#1D5BD8;color:#fff;padding:11px 15px;border-radius:22px 22px 6px 22px;font-size:15px;font-weight:600;line-height:1.4}
.dk-askp .ai{background:#F6F7FA;padding:15px;border-radius:22px 22px 22px 6px;font-size:14.5px;line-height:1.5}
.dk-askp .it{display:flex;justify-content:space-between;gap:10px;padding:6px 0}.dk-askp .it b{display:block}.dk-askp .it small{display:block;color:#5B6474;font-size:13px}.dk-askp .it span{color:#5B6474;white-space:nowrap}
.dk-askp .act{margin-top:12px;padding:12px;border-radius:16px;background:#E8EFFD}
.dk-askp .ft{padding:10px 14px 14px;display:flex;flex-direction:column;gap:8px;border-top:1px solid rgba(0,0,0,.06)}
.dk-askp .in{display:flex;align-items:center;gap:8px;background:#F1F3F7;border-radius:999px;padding:6px 6px 6px 16px}
.dk-askp .in input{flex:1;min-width:0;border:0;background:none;outline:0;font:500 16px inherit;font-family:inherit;min-height:36px}
.dk-askp .rb{width:40px;height:40px;border-radius:50%;border:0;flex:none;display:inline-flex;align-items:center;justify-content:center;cursor:pointer}
.dk-askp .dots{display:inline-flex;gap:4px}.dk-askp .dots i{width:7px;height:7px;border-radius:50%;background:#7A8394;animation:dkd 1s infinite}.dk-askp .dots i:nth-child(2){animation-delay:.15s}.dk-askp .dots i:nth-child(3){animation-delay:.3s}
@keyframes dkd{50%{opacity:.25}}
body.dk-asking .pask{opacity:0;pointer-events:none}
@media (min-width:861px){#dkai{display:none}}
@media (max-width:860px){aside nav button[data-v=profile]{display:none}.dk-askp{top:0;right:0;bottom:0;width:100%;border-radius:0;padding-top:env(safe-area-inset-top)}.dkai{width:44px;height:44px;padding:0;min-height:44px}.dkai span{display:none}.dkai{margin:auto 2px;background:#E8EFFD}}`;
    document.head.appendChild(st);
  }
  window.dkAskButton = () => { askCss(); return '<button class="dkai" id="dkai" aria-label="Ask" aria-expanded="false"><b aria-hidden="true">✦</b><span>Ask</span></button>' };
  window.dkAskBind = () => { const b = document.getElementById('dkai'); if (b && document.querySelector('.dk-askp:not(.off)')) b.setAttribute('aria-expanded', 'true'); if (b) b.onclick = () => (document.querySelector('.dk-askp:not(.off)') ? dkAskClose() : dkAsk()) };
  window.dkAskClose = () => { const p = document.querySelector('.dk-askp'); if (p) p.classList.add('off');document.body.classList.remove('dk-asking'); const b = document.getElementById('dkai'); if (b) { b.setAttribute('aria-expanded', 'false'); b.focus() } };
  window.dkAsk = async q => {
    css(); askCss(); asLoad();
    let p = document.querySelector('.dk-askp');
    const kind = { pharmacy: 'shop', lab: 'lab', hospital: 'clinic' }[ME.store.kind] || 'store';
    if (!p) {
      p = document.createElement('div'); p.className = 'dk-askp off'; p.setAttribute('role', 'dialog'); p.setAttribute('aria-label', 'Ask');
      p.innerHTML = `<div class="hd"><span style="width:36px;height:36px;border-radius:50%;background:#E8EFFD;color:#1D5BD8;display:inline-flex;align-items:center;justify-content:center;font-size:17px;flex:none" aria-hidden="true">✦</span><div style="flex:1;min-width:0"><b style="font-size:18px">Ask</b><div style="font-size:12.5px;color:#5B6474">${E(ME.store.name)} · your ${kind}’s own data only</div></div><button class="rb" style="background:#F1F3F7;font-size:20px" aria-label="Close" id="dkax">×</button></div>
        <div class="bd" id="dkab" aria-live="polite"></div>
        <div class="ft"><div class="dk-chips" id="dkas" style="gap:6px"></div><form class="in" id="dkaf"><label for="dkaq" style="position:absolute;width:1px;height:1px;overflow:hidden">Ask</label><input id="dkaq" autocomplete="off" enterkeyhint="send" placeholder="Ask about your ${kind}">${('webkitSpeechRecognition' in window || 'SpeechRecognition' in window) ? '<button type="button" class="rb" id="dkam" style="background:#fff" aria-label="Speak"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#3D4654" stroke-width="2" stroke-linecap="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg></button>' : ''}<button class="rb" style="background:#1D5BD8;color:#fff;font-size:18px" aria-label="Send">↑</button></form></div>`;
      document.body.appendChild(p);
      p.querySelector('#dkax').onclick = dkAskClose;
      p.addEventListener('keydown', e => { if (e.key === 'Escape') dkAskClose() });
      p.querySelector('#dkaf').onsubmit = e => { e.preventDefault(); const i = p.querySelector('#dkaq'), v = i.value.trim(); if (v.length > 1) { i.value = ''; asSend(v) } };
      const mb = p.querySelector('#dkam'); if (mb) mb.onclick = () => { const SR = window.SpeechRecognition || window.webkitSpeechRecognition, r = new SR(); r.lang = 'en-IN'; r.onresult = ev => { const t = ev.results[0][0].transcript; if (t) asSend(t) }; try { r.start(); toast('Listening…') } catch (e) {} };
    }
    p.classList.remove('off');document.body.classList.add('dk-asking');
    const b = document.getElementById('dkai'); if (b) b.setAttribute('aria-expanded', 'true');
    asDraw();
    if (!AS.sug) { try { AS.sug = (await api('/ask/suggest')).suggest } catch (e) { AS.sug = [] } asDraw() }
    if (q) asSend(q); else setTimeout(() => { const i = p.querySelector('#dkaq'); if (i && !('ontouchstart' in window)) i.focus() }, 50);
  };
  function asDraw() {
    const bd = document.getElementById('dkab'); if (!bd) return;
    const m = AS.msgs;
    bd.innerHTML = (m.length ? '' : `<div class="ai">Ask about your own ${E({ pharmacy: 'stock, sales and suppliers', lab: 'samples, results and controls', hospital: 'queue and follow-ups' }[ME.store.kind] || 'numbers')}. Nothing is ordered, sent or changed unless you tap it.</div>`) +
      m.map((x, i) => x.who === 'me' ? `<div class="uq">${E(x.text)}</div>` : `<div class="ai">${E(x.text)}${(x.items || []).length ? `<div style="margin-top:8px">${x.items.map(it => `<div class="it"><span style="flex:1;min-width:0;color:#0B1220;white-space:normal"><b>${E(it.title)}</b><small>${E(it.sub || '')}</small></span><span>${E(it.right || '')}</span></div>`).join('')}</div>` : ''}${x.action && !x.done ? `<div class="act">${x.action.note ? `<div style="font-size:13px;color:#5B6474;margin-bottom:10px">${E(x.action.note)}</div>` : ''}<div style="display:flex;gap:8px"><button class="dk-b v sm" style="flex:1" data-act="${i}">${E(x.action.label)}</button><button class="dk-b q sm" data-not="${i}">Not now</button></div></div>` : x.done ? `<div style="margin-top:10px;font-size:13px;color:#116634;font-weight:600">${E(x.done)}</div>` : ''}${x.ai ? '<div style="margin-top:8px;font-size:12px;color:#646D7E">Written by AI from your numbers. Check before acting.</div>' : ''}</div>`).join('') +
      (AS.busy ? '<div class="ai" style="width:72px"><span class="dots" aria-label="Thinking"><i></i><i></i><i></i></span></div>' : '');
    bd.scrollTop = bd.scrollHeight;
    const sg = document.getElementById('dkas');
    if (sg) { sg.innerHTML = (AS.sug || []).slice(0, 3).map(t => `<button class="dk-chip" style="min-height:36px;font-size:13.5px">${E(t)}</button>`).join(''); sg.querySelectorAll('button').forEach(b => b.onclick = () => asSend(b.textContent)) }
    bd.querySelectorAll('[data-act]').forEach(b => b.onclick = () => asAct(+b.dataset.act));
    bd.querySelectorAll('[data-not]').forEach(b => b.onclick = () => { AS.msgs[+b.dataset.not].done = 'Left for now.'; asSave(); asDraw() });
  }
  async function asSend(q) {
    if (AS.busy) return; AS.msgs.push({ who: 'me', text: q }); AS.busy = true; asDraw();
    try { const r = await api('/ask2', { method: 'POST', body: { q } }); AS.msgs.push({ who: 'ai', text: r.answer, items: r.items, action: r.action, ai: r.ai }) }
    catch (e) { AS.msgs.push({ who: 'ai', text: offline(e) ? 'No internet right now. Ask again when you’re back online.' : e.message }) }
    AS.busy = false; asSave(); asDraw();
  }
  function asAct(i) {
    const x = AS.msgs[i], a = x.action;
    if (a.kind === 'po') { const cur = LS.get('uh-desk-po-', []); const add = a.lines.filter(l => !cur.some(c => c.sku === l.sku)); LS.set('uh-desk-po-', cur.concat(add)); x.done = `Added ${add.length} to your order list in Purchases.`; asSave(); asDraw(); return }
    if (a.kind === 'hold') { x.done = 'Holding…'; asDraw(); Promise.all(a.visits.map(id => api(`/lab/visits/${id}/checks`, { method: 'POST', body: { hold: true } }))).then(() => { x.done = `Held ${a.visits.length}. Rerun, then release it on Results.`; asSave(); asDraw(); if (view === 'lresults') VIEWS.lresults() }).catch(e => { x.done = e.message; asDraw() }); return }
    if (a.kind === 'view') { x.done = 'Opened.'; asSave(); view = a.view; render(); if (innerWidth <= 860) dkAskClose(); }
  }

  // ----------------------------------------------------------------------------------------- the owner's brief, on Today
  window.dkBriefLoad = async function () {
    if (!ME || ME.store.kind !== 'pharmacy' || !own()) return null;
    css();
    let b; try { b = await api('/desk/brief') } catch (e) { return null }
    return host => {
    const k = b.kpi, th = b.things;
    const at = host.firstElementChild; (at ? at : host).insertAdjacentHTML(at ? 'afterend' : 'afterbegin', `<div class="dk" style="margin:0 0 18px">
      ${th.length ? `<div style="padding:22px 24px;border-radius:26px;background:#E8EFFD"><div style="display:flex;align-items:center;gap:10px"><span style="color:#1D5BD8;font-size:18px" aria-hidden="true">✦</span><h2 style="margin:0;font-size:20px">${th.length} thing${th.length > 1 ? 's' : ''} for today</h2></div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;margin-top:14px">${th.map((t, i) => `<div style="background:#fff;border-radius:20px;padding:16px;display:flex;flex-direction:column;gap:10px"><b style="font-size:15.5px">${E(t.title)}</b><div style="font-size:14px;color:#5B6474;line-height:1.45">${E(t.body)}</div><button class="dk-b sm ${i === 0 ? 'v' : ''}" style="margin-top:auto;align-self:flex-start" data-go="${E(t.action.view)}">${E(t.action.label)}</button></div>`).join('')}</div></div>` : ''}
      <div class="dk-k" style="margin-top:${th.length ? 18 : 0}px">
        ${b.branches && b.branches.length ? `<div class="dk-c"><small>Sales yesterday · all branches</small><b>${R0(b.allSalesY)}</b><span>${b.allBillsY} bill${b.allBillsY === 1 ? '' : 's'} · ${b.branches.map(x => `${E(x.area || x.name)} ${R0(x.salesY)}`).join(' · ')}</span></div>` : `<div class="dk-c"><small>Sales yesterday</small><b>${R0(k.salesY)}</b><span>${k.billsY} counter bill${k.billsY === 1 ? '' : 's'}${k.usual ? ` · usual ${R0(k.usual)}` : ''}</span></div>`}
        <div class="dk-c"><small>From Urban Health</small><b>${R0(k.appY)}</b><span>${k.appN} order${k.appN === 1 ? '' : 's'} yesterday</span></div>
        <div class="dk-c"><small>Your rating</small><b>${k.ratingN ? Number(k.rating).toFixed(1) : '—'}</b><span>${k.ratingN ? `${k.ratingN} patients` : 'no ratings yet'}</span></div>
        <div class="dk-c"><small>Owed to suppliers</small><b>${R0(k.owed)}</b><span>${k.nextDue ? 'next due ' + E(new Date(k.nextDue).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })) : 'nothing due'}</span></div></div>
      ${b.demand.length ? `<div class="dk-c" style="margin-top:18px;padding:20px 24px"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"><h2 style="margin:0;font-size:19px">Expected demand · next 2 weeks</h2><span style="font-size:13.5px;color:#5B6474">From your own bills</span></div>
        <div class="dk-tw"><table class="dk-t" style="min-width:640px"><thead><tr><th>Medicine</th><th>Usual</th><th>Expected</th><th>In stock</th><th class="r">Suggested</th></tr></thead><tbody>${b.demand.map(d => `<tr><td><b>${E(d.name)}</b></td><td>${d.usual}</td><td><span class="dk-pl a">${d.expected} · ${d.ratio}× usual</span></td><td>${d.qty}</td><td class="r"><b>${d.suggest ? 'Order ' + d.suggest : 'Covered'}</b></td></tr>`).join('')}</tbody></table></div></div>` : ''}</div>`);
    host.querySelectorAll('[data-go]').forEach(x => x.onclick = () => { view = x.dataset.go === 'stock' ? 'dstock' : x.dataset.go; render() });
    };
  };
})();
