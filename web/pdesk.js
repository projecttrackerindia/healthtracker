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
  const SRCH = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#6E6E73" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>';

  function css() {
    if (document.getElementById('dkcss')) return;
    const st = document.createElement('style'); st.id = 'dkcss';
    st.textContent = `
.dk{color:#111214;padding-bottom:96px}.dk *{box-sizing:border-box}
.dk-h{display:flex;align-items:flex-end;justify-content:space-between;gap:12px 16px;flex-wrap:wrap;margin:0 0 22px}
.dk-eb{font-size:13px;font-weight:700;letter-spacing:.06em;color:#0B8A7C;text-transform:uppercase}
.dk-h h1{margin:8px 0 0!important;font-size:44px!important;line-height:1.05!important;letter-spacing:-.03em!important;font-weight:800!important}
.dk-c{background:#fff;border-radius:26px;box-shadow:0 10px 30px rgba(20,24,40,.06)}
.dk-pl{display:inline-flex;align-items:center;gap:6px;padding:5px 11px;border-radius:999px;font-size:13px;font-weight:600;white-space:nowrap;line-height:1.3}
.dk-pl.g{background:#E8F5EC;color:#1A7F37}.dk-pl.a{background:#FFF4E0;color:#9A5B00}.dk-pl.r{background:#FDECEA;color:#B3261E}.dk-pl.n{background:#F2F2EF;color:#515154}.dk-pl.t{background:#E8F2F0;color:#0B8A7C}.dk-pl.o{background:#FFF1E6;color:#B54708}
.dk-b{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:48px;padding:0 22px;border-radius:999px!important;border:0;font:700 15.5px/1.2 inherit;font-family:inherit;cursor:pointer;white-space:nowrap;background:#ECECE8;color:#111214;text-decoration:none}
.dk-b.p{background:#0B8A7C;color:#fff}.dk-b.v{background:#5E5CE6;color:#fff}.dk-b.q{background:none;color:#515154;padding:0 12px}.dk-b.r{background:#B3261E;color:#fff}
.dk-b.sm{min-height:40px;padding:0 16px;font-size:14px}.dk-b:disabled{opacity:.45;cursor:default}.dk-b.w{width:100%}
.dk-row{display:flex;flex-wrap:wrap;gap:20px;align-items:flex-start}
.dk-main{flex:999 1 560px;min-width:0;display:flex;flex-direction:column;gap:16px}.dk-side{flex:1 1 360px;min-width:0}
.dk-k{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px}
.dk-k>div{padding:20px 22px}.dk-k small{display:block;font-size:14.5px;color:#515154;font-weight:600}.dk-k b{display:block;font-size:36px;font-weight:800;letter-spacing:-.02em;margin:6px 0 2px;line-height:1.1}.dk-k span{display:block;font-size:13.5px;color:#515154}
.dk-tw{overflow-x:auto;margin-top:10px}
table.dk-t{display:table!important;width:100%;border-collapse:collapse;font-size:15px!important}
.dk-t th{padding:10px 10px 10px 0;font-size:12.5px;font-weight:700;letter-spacing:.04em;color:#6E6E73;text-align:left;text-transform:uppercase;white-space:nowrap}
.dk-t td{padding:14px 10px 14px 0!important;border-top:1px solid rgba(0,0,0,.07);vertical-align:middle;font-size:15px!important;background:none!important}
.dk-t td small{display:block;font-size:13px;color:#6E6E73}.dk-t .r{text-align:right}
.dk-in{width:100%;min-height:50px;border-radius:16px;border:0;background:#F2F2EF;padding:0 16px;font:600 16px inherit;font-family:inherit;outline:0}
.dk-in:focus{box-shadow:0 0 0 2px #0B8A7C inset}
.dk-lb{display:block;font-size:13px;font-weight:700;color:#515154;margin:0 0 8px}
.dk-seg{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);background:#ECECE8;border-radius:999px;padding:4px;gap:4px}
.dk-seg button{min-height:42px;border:0;border-radius:999px;background:none;font:600 15px inherit;font-family:inherit;color:#515154;cursor:pointer;white-space:nowrap;padding:0 12px}
.dk-seg button[aria-selected=true]{background:#fff;color:#111214;font-weight:700;box-shadow:0 1px 3px rgba(0,0,0,.1)}
.dk-chips{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.dk-chip{border:0;border-radius:999px;min-height:38px;padding:0 16px;font:600 14px inherit;font-family:inherit;background:#F2F2EF;color:#111214;cursor:pointer;white-space:nowrap}
.dk-chip[aria-pressed=true]{background:#111214;color:#fff}
.dk-qt{display:inline-flex;align-items:center;gap:2px;background:#F2F2F5;border-radius:999px;padding:3px}
.dk-qt button{width:36px;height:36px;border-radius:50%;border:0;background:#fff;font:700 17px inherit;font-family:inherit;cursor:pointer;color:#111214}
.dk-qt b{min-width:30px;text-align:center}
.dk-sw{width:51px;height:31px;border-radius:999px;border:0;background:#D1D1D6;position:relative;flex:none;cursor:pointer;transition:background .2s}
.dk-sw::before{content:'';position:absolute;left:2px;top:2px;width:27px;height:27px;border-radius:50%;background:#fff;box-shadow:0 2px 4px rgba(0,0,0,.2);transition:transform .2s}
.dk-sw[aria-checked=true]{background:#34C759}.dk-sw[aria-checked=true]::before{transform:translateX(20px)}
.dk-ck{width:26px;height:26px;border-radius:50%;border:2px solid #C7C7CC;background:#fff;flex:none;display:inline-flex;align-items:center;justify-content:center;cursor:pointer;padding:0}
.dk-ck[aria-checked=true]{border:0;background:#34C759}.dk-ck.o[aria-checked=false]{border-color:#B54708}
.dk-ai{display:flex;gap:14px;align-items:center;flex-wrap:wrap;padding:16px 20px;border-radius:24px;background:#F0F0FE;font-size:15px;line-height:1.45}
.dk-ai>i{color:#5E5CE6;font-style:normal;font-size:18px}
.dk-sk{border-radius:26px;background:linear-gradient(90deg,#fff,#F7F7F5,#fff);background-size:200% 100%;animation:dksk 1.4s infinite}
@keyframes dksk{to{background-position:-200% 0}}
@media (prefers-reduced-motion:reduce){.dk-sk{animation:none}}
.dk-line{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr) auto minmax(80px,auto);gap:12px;align-items:center;padding:14px 0;border-top:1px solid rgba(0,0,0,.07)}
.dk-line .nm b{display:block}.dk-line .nm small,.dk-line .bt{font-size:13px;color:#6E6E73}.dk-line .am{text-align:right;font-weight:700}
.dk-res{display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px;padding:12px 14px;border-radius:20px}
.dk-res .nm{flex:1 1 240px;min-width:0}.dk-res .nm b{display:block;font-size:16px}.dk-res .nm small{display:block;font-size:13.5px;color:#515154;margin-top:2px}
.dk-res .pr{font-weight:700;font-size:16px;min-width:70px;text-align:right;margin-left:auto}
.dk-res.on{background:#F3F8F7}
.dk-sum{display:flex;flex-direction:column;gap:9px;font-size:15px;border-top:1px solid rgba(0,0,0,.07);padding-top:14px}
.dk-sum>div{display:flex;justify-content:space-between;gap:10px}.dk-sum span:first-child{color:#515154}
.dk-off{display:flex;gap:10px;align-items:center;padding:12px 16px;border-radius:20px;background:#3A3A3C;color:#fff;margin:0 0 16px;font-size:14px;line-height:1.35}
.dk-note{font-size:12.5px;color:#6E6E73;line-height:1.45;margin:0}
.dk-sheet{position:fixed;inset:0;z-index:80;background:rgba(20,24,40,.32);display:flex;align-items:center;justify-content:center;padding:16px}
.dk-sheet>div{background:#fff;border-radius:28px;width:min(560px,100%);max-height:calc(100vh - 32px);overflow-y:auto;padding:24px;box-shadow:0 24px 60px rgba(20,24,40,.25)}
.dk-sheet h2{margin:0 0 14px;font-size:22px;letter-spacing:-.02em}
.dk-grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px}
.dk-ed input{width:100%;min-height:38px;border-radius:12px;border:0;background:#F2F2EF;padding:0 8px;font:600 14.5px inherit;font-family:inherit}
.dk-ed tr.ck td{background:#FFF8EC!important}.dk-ed tr.ck input.ck{box-shadow:0 0 0 2px #9A5B00 inset}
.dk-ph{aspect-ratio:3/4;border-radius:18px;background:#ECECE8;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:8px;color:#6E6E73;font-size:14px;font-weight:600;overflow:hidden}
.dk-ph img{width:100%;height:100%;object-fit:contain;background:#fff}
@media (max-width:700px){
 .dk-h h1{font-size:34px!important}
 .dk-line{grid-template-columns:minmax(0,1fr) auto;grid-template-areas:"n q" "b a"}
 .dk-line .nm{grid-area:n}.dk-line .bt{grid-area:b}.dk-line .dk-qt{grid-area:q}.dk-line .am{grid-area:a}
 .dk-k b{font-size:30px}
}`;
    document.head.appendChild(st);
  }

  function shell(eb, title, right, body) {
    css();
    $('#main').innerHTML = `<div class="dk"><div class="dk-h"><div><div class="dk-eb">${E(eb)}</div><h1>${E(title)}</h1></div><div class="dk-chips" id="dkhr">${right || ''}</div></div>${body}</div>`;
  }
  function sheet(html) {
    const d = document.createElement('div'); d.className = 'dk-sheet'; d.innerHTML = `<div role="dialog" aria-modal="true">${html}</div>`;
    d.addEventListener('click', e => { if (e.target === d) d.remove() });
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
    hr.innerHTML = (day ? `<span class="dk-pl g">${day.count} bill${day.count === 1 ? '' : 's'} today${own() ? ' · ' + R0(day.total) : ''}</span>` : '') +
      (held.length ? `<button class="dk-pl a" id="dkheld" style="border:0;cursor:pointer;min-height:32px">${held.length} held bill${held.length > 1 ? 's' : ''}</button>` : '');
    const hb = $('#dkheld'); if (hb) hb.onclick = pickHeld;
  }
  function drawRes() {
    const el = $('#dkres'); if (!el) return; const m = findMeds(CT.q);
    if (!CT.q.trim()) {
      const often = ((CAT && CAT.items) || []).filter(x => x.qty > 0).sort((a, b) => b.perDay - a.perDay).slice(0, 6);
      el.innerHTML = often.length ? `<div style="padding:10px 12px"><div style="font-size:13px;font-weight:700;color:#6E6E73;margin-bottom:8px">OFTEN SOLD</div><div class="dk-chips">${often.map(x => `<button class="dk-chip" data-sku="${E(x.sku)}">${E(x.name)}</button>`).join('')}</div></div>`
        : `<div style="padding:22px 14px;color:#6E6E73;font-size:15px">Type a medicine name or salt. ${((CAT && CAT.items) || []).length ? '' : 'Your shelf is empty: add a purchase first.'}</div>`;
      el.querySelectorAll('[data-sku]').forEach(b => b.onclick = () => add(CAT.items.find(i => i.sku === b.dataset.sku)));
      return;
    }
    if (!m.length) { el.innerHTML = `<div style="padding:22px 14px;color:#6E6E73;font-size:15px">Nothing on your shelf matches “${E(CT.q)}”.</div>`; return }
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
    if (!n) { el.innerHTML = `<div style="padding:40px 8px 24px;text-align:center;color:#6E6E73;font-size:15px">Add medicines from the search above.</div>`; return }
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
      ${CT.app ? `<div style="display:flex;gap:12px;align-items:center;padding:14px;border-radius:20px;background:#F3F8F7"><div style="flex:1;min-width:0"><b style="font-size:15px">Uses Urban Health</b><div style="font-size:13px;color:#515154">Send the bill to their app, for their medicines and reminders</div></div><button class="dk-sw" role="switch" aria-checked="${CT.send}" aria-label="Send the bill to their app" id="dksend"></button></div>` : ''}
      ${rxs.length ? `<div style="display:flex;gap:12px;align-items:flex-start;padding:14px;border-radius:20px;background:#FFF1E6"><button class="dk-ck o" role="checkbox" aria-checked="${CT.rx.seen}" aria-label="Prescription seen" id="dkrx">${CT.rx.seen ? CHECK : ''}</button><div style="font-size:14px;line-height:1.4"><b>${E(rxs.map(l => l.name).join(', '))} need${rxs.length === 1 ? 's' : ''} a prescription.</b> Tick when the pharmacist has seen it.</div></div>` : ''}
      ${h1 ? `<div style="display:flex;flex-direction:column;gap:10px;padding:14px;border-radius:20px;background:#FDECEA"><b style="font-size:14px;color:#5C1410">Schedule H1 register</b>
         <input class="dk-in" id="dkrp" placeholder="Patient’s name" value="${E(CT.rx.patient)}" style="background:#fff;min-height:44px">
         <input class="dk-in" id="dkra" placeholder="Patient’s address (area)" value="${E(CT.rx.address)}" style="background:#fff;min-height:44px">
         <div class="dk-grid2" style="grid-template-columns:repeat(auto-fit,minmax(140px,1fr))"><input class="dk-in" id="dkrd" placeholder="Doctor’s name" value="${E(CT.rx.doctor)}" style="background:#fff;min-height:44px"><input class="dk-in" id="dkrg" placeholder="Doctor’s reg. no." value="${E(CT.rx.reg)}" style="background:#fff;min-height:44px"></div></div>` : ''}
      <div><div class="dk-lb">Discount</div><div class="dk-seg" role="tablist" aria-label="Discount">${caps.map(c => `<button role="tab" aria-selected="${CT.disc === c}" data-d="${c}">${c}%</button>`).join('')}</div></div>
      <div class="dk-sum"><div><span>MRP total</span><span>${R(t.mrp)}</span></div>${t.disc ? `<div><span>Discount ${CT.disc}%</span><span style="color:#1A7F37">− ${R(t.disc)}</span></div>` : ''}
        <div><span>GST included</span><span>${R(t.tax)}</span></div>${t.round ? `<div><span>Round off</span><span>${t.round > 0 ? '+' : '−'} ${R(Math.abs(t.round))}</span></div>` : ''}
        <div style="align-items:baseline;margin-top:4px"><b style="font-size:17px">To collect</b><b style="font-size:34px;letter-spacing:-.02em">${R0(t.total)}</b></div></div>
      <div class="dk-seg" role="tablist" aria-label="Payment">${['upi', 'cash', 'card'].map(p => `<button role="tab" aria-selected="${CT.pay === p}" data-pay="${p}">${p === 'upi' ? 'UPI' : p[0].toUpperCase() + p.slice(1)}</button>`).join('')}</div>
      <button class="dk-b p w" id="dkgo" style="min-height:54px;font-size:17px" ${n ? '' : 'disabled'}>${CT.pay === 'upi' ? 'Paid by UPI' : CT.pay === 'card' ? 'Paid by card' : 'Collect cash'} · ${R0(t.total)}</button>
      <p class="dk-note">${CT.pay === 'upi' ? 'Check the customer’s payment screen shows this amount to your shop before you tap.' : 'GST bill with your GSTIN and drug licence. Stock updates as soon as you tap.'}</p>`;
    const ph = $('#dkph'); let tmo;
    ph.oninput = () => { CT.phone = ph.value; clearTimeout(tmo); const d = ph.value.replace(/\D/g, ''); if (d.length >= 10 && navigator.onLine) tmo = setTimeout(async () => { try { const r = await api('/desk/customer?phone=' + encodeURIComponent(d)); if (r.app !== CT.app) { CT.app = r.app; drawPay(); const p = $('#dkph'); p.focus(); p.setSelectionRange(p.value.length, p.value.length) } } catch (e) {} }, 350); else if (CT.app && d.length < 10) { CT.app = false; drawPay(); const p = $('#dkph'); p.focus() } };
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
    shell(`${ME.store.name} · stock`, 'Stock', `<button class="dk-b" id="dkprices">App prices</button><button class="dk-b p" id="dkbuy">Add a purchase</button>`,
      `<div class="dk-k" id="dkk">${'<div class="dk-c dk-sk" style="height:128px"></div>'.repeat(own() ? 4 : 3)}</div><div id="dktip"></div>
       <div class="dk-c" style="margin-top:18px;padding:20px 24px;min-height:420px"><div class="dk-chips" id="dkf"></div><div id="dkst"><div class="dk-sk" style="height:300px;margin-top:14px;border-radius:18px"></div></div></div>`);
    $('#dkprices').onclick = () => { view = 'prices'; render() };
    $('#dkbuy').onclick = () => { PU.edit = blankInvoice(); view = 'purchases'; render() };
    try { ST.data = await api('/desk/stock') } catch (e) { $('#dkst').innerHTML = `<div style="padding:30px;color:#6E6E73">${E(e.message)}</div>`; return }
    drawStock();
  };
  function drawStock() {
    const d = ST.data, k = d.kpi;
    $('#dkk').innerHTML = `<div class="dk-c"><small>Expiring in 60 days</small><b>${k.expiring}</b><span style="color:${k.expiring ? '#9A5B00' : '#515154'};font-weight:600">${k.expiring ? (own() ? R0(k.expiringValue) + ' at cost · ' : '') + 'return or sell first' : 'nothing close to expiry'}</span></div>
      <div class="dk-c"><small>Running low</small><b>${k.low}</b><span>below your reorder level</span></div>
      <div class="dk-c"><small>Out of stock</small><b>${k.out}</b><span style="color:${k.out ? '#B3261E' : '#515154'};font-weight:${k.out ? 600 : 400}">${k.out ? 'families see another shop' : 'everything on the shelf'}</span></div>
      ${k.value != null ? `<div class="dk-c"><small>Stock value</small><b>${R0(k.value)}</b><span>at purchase price · ${k.count} medicines</span></div>` : ''}`;
    $('#dktip').innerHTML = d.tip ? `<div class="dk-ai" style="margin-top:18px"><i aria-hidden="true">✦</i><div style="flex:1;min-width:240px"><b>${d.tip.n} batch${d.tip.n > 1 ? 'es' : ''} from ${E(d.tip.supplier)} expire soon.</b> Their return window closes in ${d.tip.daysToClose} day${d.tip.daysToClose === 1 ? '' : 's'}, so you get ${R0(d.tip.credit)} credit instead of a loss.</div><button class="dk-b v sm" id="dkret">Make the return list</button><button class="dk-b q sm" id="dknot">Not now</button></div>` : '';
    if (d.tip) { $('#dkret').onclick = () => returnList(d.tip.batches); $('#dknot').onclick = () => { $('#dktip').innerHTML = '' } }
    const att = d.items.filter(x => x.status !== 'ok');
    const F = [['attention', `Needs attention · ${att.length}`], ['expiring', 'Expiring soon'], ['low', 'Running low'], ['out', 'Out of stock'], ['all', 'All medicines']];
    $('#dkf').innerHTML = F.map(([k, n]) => `<button class="dk-chip" aria-pressed="${ST.f === k}" data-f="${k}">${n}</button>`).join('') +
      `<label style="margin-left:auto;display:flex;align-items:center;gap:8px;background:#F2F2EF;border-radius:999px;padding:0 14px;min-height:40px;min-width:min(240px,100%)">${SRCH.replace('20', '17').replace('20', '17')}<input id="dksq" aria-label="Search stock" placeholder="Search stock" value="${E(ST.q)}" style="border:0;background:none;outline:0;font:500 14.5px inherit;font-family:inherit;flex:1;min-width:0;min-height:38px"></label>`;
    $('#dkf').querySelectorAll('[data-f]').forEach(b => b.onclick = () => { ST.f = b.dataset.f; drawStock() });
    const sq = $('#dksq'); sq.oninput = () => { ST.q = sq.value; drawRows() };
    drawRows();
  }
  function drawRows() {
    const d = ST.data, q = ST.q.trim().toLowerCase();
    let rows = d.items.filter(x => ST.f === 'all' ? true : ST.f === 'attention' ? x.status !== 'ok' : ST.f === 'expiring' ? (x.status === 'expiring' || x.status === 'expired') : x.status === ST.f);
    if (q) rows = d.items.filter(x => x.name.toLowerCase().includes(q) || (x.salt || '').toLowerCase().includes(q));
    const el = $('#dkst');
    if (!rows.length) { el.innerHTML = `<div style="padding:60px 10px;text-align:center;color:#6E6E73;font-size:15px">${d.items.length ? 'Nothing here. All good.' : 'No stock yet. Add a purchase to fill your shelf.'}</div>`; return }
    const exp = x => { const b = x.batches[0]; if (!b) return '<span style="color:#6E6E73">—</span>'; const c = b.days < 0 ? 'r' : b.days <= 90 ? (b.days <= 31 ? 'r' : 'a') : ''; return c ? `<span class="dk-pl ${c}">${E(mon(b.exp))} · ${ago(b.days)}</span>` : E(mon(b.exp)) };
    const inst = x => x.status === 'out' ? '<span class="dk-pl r">Out of stock</span>' : x.status === 'low' ? `<span class="dk-pl a">${x.qty} left · reorder at ${x.reorder}</span>` : `${x.qty} ${x.batches.length > 1 ? `· ${x.batches.length} batches` : ''}`;
    const step = x => !x.step ? '<span style="color:#1A7F37;font-weight:600;font-size:14px">All good</span>' : `<button class="dk-b sm ${x.step.kind === 'reorder' ? 'p' : ''}" data-s="${E(x.sku)}">${E(x.step.label)}</button>`;
    el.innerHTML = `<div class="dk-tw"><table class="dk-t" style="min-width:860px"><thead><tr><th>Medicine</th><th>Batch</th><th>Expiry</th><th>In stock</th><th>Supplier</th><th class="r">Next step</th></tr></thead><tbody>${rows.slice(0, 200).map(x => `<tr>
      <td><button data-lv="${E(x.sku)}" style="all:unset;cursor:pointer"><b>${E(x.name)}</b></button><small>${E([x.salt, x.form].filter(Boolean).join(' · '))}</small></td>
      <td>${E(x.batches.map(b => b.batch).filter(Boolean).join(' · ') || (x.noBatch ? 'No batch details' : '—'))}</td><td>${exp(x)}</td><td>${inst(x)}</td><td style="color:#515154">${E(x.supplier || '—')}</td><td class="r">${step(x)}</td></tr>`).join('')}</tbody></table></div>`;
    el.querySelectorAll('[data-s]').forEach(b => b.onclick = () => { const x = d.items.find(i => i.sku === b.dataset.s); if (x.step.kind === 'return') returnList([x.step.batch]); else if (x.step.kind === 'reorder') toOrder(x, x.step.qty); else toast('Sell this batch first at the counter.') });
    el.querySelectorAll('[data-lv]').forEach(b => b.onclick = () => setLevel(d.items.find(i => i.sku === b.dataset.lv)));
  }
  function setLevel(x) {
    const d = sheet(`<h2>${E(x.name)}</h2><label class="dk-lb" for="dklv">Reorder when stock falls to</label><input class="dk-in" id="dklv" inputmode="numeric" value="${x.reorder || ''}" placeholder="e.g. 30"><p class="dk-note" style="margin-top:8px">Sells about ${x.perDay} a day over the last 30 days.</p><div style="display:flex;gap:10px;margin-top:16px"><button class="dk-b w" data-x>Cancel</button><button class="dk-b p w" data-ok>Save</button></div>`);
    d.querySelector('[data-x]').onclick = () => d.remove();
    d.querySelector('[data-ok]').onclick = async () => { const v = parseInt($('#dklv').value || '0', 10); try { await api(`/desk/stock/${encodeURIComponent(x.sku)}/level`, { method: 'PUT', body: { reorder: isNaN(v) ? 0 : v } }); d.remove(); ST.data = await api('/desk/stock'); drawStock() } catch (e) { toast(e.message) } };
  }
  async function returnList(ids) {
    const all = ST.data.items.flatMap(x => x.batches.map(b => ({ ...b, name: x.name, supplier: x.supplier }))), list = all.filter(b => ids.includes(b.id));
    const d = sheet(`<h2>Return to ${E(list[0] ? list[0].supplier || 'supplier' : 'supplier')}</h2><div>${list.map(b => `<div style="display:flex;justify-content:space-between;gap:10px;padding:10px 0;border-top:1px solid rgba(0,0,0,.07)"><span><b>${E(b.name)}</b><br><small style="color:#6E6E73">Batch ${E(b.batch)} · Exp ${E(mon(b.exp))}</small></span><span>${b.qty} strips</span></div>`).join('')}</div><p class="dk-note" style="margin:10px 0 0">These come off your shelf now. Hand them over with the printed list.</p><div style="display:flex;gap:10px;margin-top:16px"><button class="dk-b w" data-x>Cancel</button><button class="dk-b p w" data-ok>Take off shelf and print</button></div>`);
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
    let r; try { r = await api('/desk/purchases') } catch (e) { $('#dkpl').innerHTML = `<p style="color:#6E6E73">${E(e.message)}</p>`; return }
    $('#dkpl').innerHTML = r.purchases.length ? `<div class="dk-tw"><table class="dk-t" style="min-width:640px"><thead><tr><th>Date</th><th>Supplier</th><th>Invoice</th><th>Strips</th><th class="r">Total</th><th class="r"></th></tr></thead><tbody>${r.purchases.map(p => `<tr><td>${E(new Date(p.date).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }))}</td><td><b>${E(p.supplier)}</b></td><td>${E(p.invoiceNo || '—')}</td><td>${p.strips}</td><td class="r"><b>${R0(p.total)}</b>${p.owed && own() ? `<small>${R0(p.owed)} to pay · by ${E(new Date(p.due).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }))}</small>` : ''}</td><td class="r">${p.status === 'draft' ? `<button class="dk-b sm" data-open="${p.id}">Finish</button>` : '<span class="dk-pl g">Added</span>'}</td></tr>`).join('')}</tbody></table></div>`
      : `<div style="padding:60px 10px;text-align:center;color:#6E6E73;font-size:15px">No invoices yet. Photograph your next supplier invoice and the lines fill in for you to check.</div>`;
    $('#dkpl').querySelectorAll('[data-open]').forEach(b => b.onclick = () => { const p = r.purchases.find(x => x.id === b.dataset.open); PU.edit = { id: p.id, supplier: p.supplier, invoiceNo: p.invoiceNo, date: p.date, dueDays: 30, returnDays: 0, supplierGstin: '', lines: p.lines.map(l => ({ ...l })) }; invoiceEditor() });
    if ($('#dkow')) $('#dkow').innerHTML = `<h2 style="margin:0 0 12px;font-size:19px">Owed to suppliers</h2>${r.owed.length ? r.owed.map(o => `<div style="display:flex;justify-content:space-between;gap:10px;padding:10px 0;border-top:1px solid rgba(0,0,0,.07)"><span><b>${E(o.supplier)}</b><br><small style="color:#6E6E73">next by ${E(new Date(o.nextDue).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }))}</small></span><b>${R0(o.owed)}</b></div>`).join('') : '<p class="dk-note" style="font-size:14px">Nothing owed.</p>'}`;
  };
  function drawPO() {
    const l = LS.get('uh-desk-po-', []), el = $('#dkpo'); if (!el) return;
    el.innerHTML = `<h2 style="margin:0 0 12px;font-size:19px">To order</h2>${l.length ? l.map((o, i) => `<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 0;border-top:1px solid rgba(0,0,0,.07)"><span><b>${E(o.name)}</b><br><small style="color:#6E6E73">${E(o.supplier || 'Any supplier')}</small></span><span style="display:flex;gap:8px;align-items:center"><b>${o.qty}</b><button class="dk-b q sm" data-rm="${i}" aria-label="Remove ${E(o.name)}">×</button></span></div>`).join('') + `<button class="dk-b p w" id="dkposend" style="margin-top:12px">Send order on WhatsApp</button>` : '<p class="dk-note" style="font-size:14px">Tap Reorder on the Stock page to build an order.</p>'}`;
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
        ${p.lines.map((l, i) => `<tr class="${l.check ? 'ck' : ''}"><td style="min-width:180px"><input data-i="${i}" data-k="name" value="${E(l.name)}" aria-label="Medicine">${l.check ? `<small style="color:#9A5B00;font-weight:600">Please check the ${E(l.check === 'exp' ? 'expiry' : l.check)}</small>` : ''}</td>
          <td><input data-i="${i}" data-k="batch" value="${E(l.batch)}" aria-label="Batch" class="${l.check === 'batch' ? 'ck' : ''}" style="width:96px"></td><td><input data-i="${i}" data-k="exp" value="${E(l.exp)}" placeholder="MM/YYYY" aria-label="Expiry" class="${l.check === 'exp' ? 'ck' : ''}" style="width:96px"></td>
          <td><input data-i="${i}" data-k="qty" value="${l.qty || ''}" inputmode="numeric" aria-label="Quantity" class="${l.check === 'qty' ? 'ck' : ''}" style="width:64px"></td><td><input data-i="${i}" data-k="free" value="${l.free || ''}" inputmode="numeric" aria-label="Free" style="width:56px"></td>
          <td><input data-i="${i}" data-k="rate" value="${l.rate || ''}" inputmode="decimal" aria-label="Rate" class="${l.check === 'rate' ? 'ck' : ''}" style="width:80px"></td><td><input data-i="${i}" data-k="mrp" value="${l.mrp || ''}" inputmode="decimal" aria-label="MRP" class="${l.check === 'mrp' ? 'ck' : ''}" style="width:80px"></td>
          <td><input data-i="${i}" data-k="gst" value="${l.gst}" inputmode="decimal" aria-label="GST" style="width:56px"></td><td class="r" data-amt="${i}" style="font-weight:700;white-space:nowrap">${R((+l.qty || 0) * (+l.rate || 0))}</td><td><button class="dk-b q sm" data-del="${i}" aria-label="Remove line">×</button></td></tr>`).join('')}</tbody></table></div>
        <button class="dk-b sm" id="dkadd" style="margin-top:12px">Add a line</button>
        <div style="display:flex;flex-wrap:wrap;gap:20px;justify-content:space-between;align-items:flex-end;border-top:1px solid rgba(0,0,0,.07);margin-top:14px;padding-top:16px">
          <div style="font-size:14.5px;color:#515154;line-height:1.6" id="dktx">Taxable ${R(t.taxable)} · GST ${R(t.tax)}${p.read && p.read.printedTotal ? `<br>${p.read.matches ? 'Matches the invoice total.' : `The invoice says ${R(p.read.printedTotal)}. Please check the lines.`}` : ''}</div>
          <div style="text-align:right"><div style="font-size:14px;color:#515154;font-weight:600">Invoice total</div><div style="font-size:34px;font-weight:800;letter-spacing:-.02em" id="dktt">${R0(t.total)}</div></div></div>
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

  // ----------------------------------------------------------------------------------------- Records
  const RC = { tab: 'h1', month: new Date().toISOString().slice(0, 7) };
  VIEWS.records = async () => {
    const tabs = [['h1', 'H1 register']].concat(own() ? [['gst', 'GST']] : []);
    shell(`Registers and tax · ${ME.store.name}`, 'Records', `<input type="month" class="dk-in" id="dkmo" value="${RC.month}" aria-label="Month" style="width:auto;min-height:44px"><div class="dk-seg" role="tablist" aria-label="Records">${tabs.map(([k, n]) => `<button role="tab" aria-selected="${RC.tab === k}" data-t="${k}">${n}</button>`).join('')}</div>`,
      `<div id="dkrc"><div class="dk-c dk-sk" style="height:420px"></div></div>`);
    document.querySelectorAll('[data-t]').forEach(b => b.onclick = () => { RC.tab = b.dataset.t; VIEWS.records() });
    $('#dkmo').onchange = e => { RC.month = e.target.value; VIEWS.records() };
    try { RC.tab === 'gst' ? await gstPane() : await h1Pane() } catch (e) { $('#dkrc').innerHTML = `<div class="dk-c" style="padding:30px;color:#6E6E73">${E(e.message)}</div>` }
  };
  async function h1Pane() {
    const r = await api('/desk/h1?month=' + RC.month);
    $('#dkrc').innerHTML = `<div class="dk-c" style="padding:20px 24px;min-height:420px"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"><div><h2 style="margin:0;font-size:19px">Schedule H1 register · ${E(new Date(RC.month + '-01').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' }))}</h2><div style="font-size:13.5px;color:#515154;margin-top:2px">Filled in from each bill. ${r.gaps ? `<b style="color:#9A5B00">${r.gaps} entr${r.gaps > 1 ? 'ies need' : 'y needs'} details.</b>` : 'Nothing to write by hand.'}</div></div><button class="dk-b sm" id="dkh1p" ${r.entries.length ? '' : 'disabled'}>Print for the inspector</button></div>
      ${r.entries.length ? `<div class="dk-tw"><table class="dk-t" style="min-width:820px"><thead><tr><th>Date · bill</th><th>Medicine · qty</th><th>Patient</th><th>Doctor</th><th class="r"></th></tr></thead><tbody>${r.entries.map(x => `<tr style="${x.missing.length && !x.cancelled ? 'background:#FFF8EC' : ''}"><td><b>${E(new Date(x.t * 1000).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }))}</b><small>Bill ${x.no}${x.cancelled ? ' · cancelled' : ''}</small></td><td><b>${E(x.name)}</b><small>${x.qty} · ${E(x.batches || '—')}</small></td><td>${E(x.patient || '—')}<small>${E(x.address || '')}</small></td><td>${x.doctor ? E(x.doctor) + `<small>${x.reg ? 'Reg. ' + E(x.reg) : ''}</small>` : '<span style="color:#9A5B00;font-weight:600">Doctor’s name missing</span>'}</td><td class="r">${x.missing.length && !x.cancelled ? `<button class="dk-b sm" style="background:#9A5B00;color:#fff" data-fix="${x.bill}">Complete entry</button>` : ''}</td></tr>`).join('')}</tbody></table></div>`
        : `<div style="padding:60px 10px;text-align:center;color:#6E6E73;font-size:15px">No Schedule H1 medicines sold this month.</div>`}
      <p class="dk-note" style="margin-top:12px">Kept for as long as the law asks, and never deleted when a bill is cancelled.</p></div>`;
    const pb = $('#dkh1p'); if (pb) pb.onclick = () => { const w = window.open('', '_blank'); if (!w) return; w.document.write(`<!doctype html><title>H1 register</title><style>body{font:12px system-ui;margin:20px}td,th{padding:6px;border:1px solid #ccc;text-align:left;vertical-align:top}table{border-collapse:collapse;width:100%}</style><h2>${E(ME.store.name)} · Schedule H1 register · ${E(RC.month)}</h2><table><tr><th>Date</th><th>Bill</th><th>Medicine</th><th>Qty</th><th>Batch</th><th>Patient &amp; address</th><th>Prescriber &amp; reg. no.</th></tr>${r.entries.map(x => `<tr><td>${new Date(x.t * 1000).toLocaleDateString('en-IN')}</td><td>${x.no}${x.cancelled ? ' (cancelled)' : ''}</td><td>${E(x.name)}</td><td>${x.qty}</td><td>${E(x.batches)}</td><td>${E(x.patient)}<br>${E(x.address)}</td><td>${E(x.doctor)}<br>${E(x.reg)}</td></tr>`).join('')}</table><script>print()<\/script>`); w.document.close() };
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

  // ----------------------------------------------------------------------------------------- the owner's brief, on Today
  window.dkBriefLoad = async function () {
    if (!ME || ME.store.kind !== 'pharmacy' || !own()) return null;
    css();
    let b; try { b = await api('/desk/brief') } catch (e) { return null }
    return host => {
    const k = b.kpi, th = b.things;
    const at = host.firstElementChild; (at ? at : host).insertAdjacentHTML(at ? 'afterend' : 'afterbegin', `<div class="dk" style="margin:0 0 18px">
      ${th.length ? `<div style="padding:22px 24px;border-radius:26px;background:#F0F0FE"><div style="display:flex;align-items:center;gap:10px"><span style="color:#5E5CE6;font-size:18px" aria-hidden="true">✦</span><h2 style="margin:0;font-size:20px">${th.length} thing${th.length > 1 ? 's' : ''} for today</h2></div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;margin-top:14px">${th.map((t, i) => `<div style="background:#fff;border-radius:20px;padding:16px;display:flex;flex-direction:column;gap:10px"><b style="font-size:15.5px">${E(t.title)}</b><div style="font-size:14px;color:#515154;line-height:1.45">${E(t.body)}</div><button class="dk-b sm ${i === 0 ? 'v' : ''}" style="margin-top:auto;align-self:flex-start" data-go="${E(t.action.view)}">${E(t.action.label)}</button></div>`).join('')}</div></div>` : ''}
      <div class="dk-k" style="margin-top:${th.length ? 18 : 0}px">
        <div class="dk-c"><small>Sales yesterday</small><b>${R0(k.salesY)}</b><span>${k.billsY} counter bill${k.billsY === 1 ? '' : 's'}${k.usual ? ` · usual ${R0(k.usual)}` : ''}</span></div>
        <div class="dk-c"><small>From Urban Health</small><b>${R0(k.appY)}</b><span>${k.appN} order${k.appN === 1 ? '' : 's'} yesterday</span></div>
        <div class="dk-c"><small>Your rating</small><b>${k.ratingN ? Number(k.rating).toFixed(1) : '—'}</b><span>${k.ratingN ? `${k.ratingN} patients` : 'no ratings yet'}</span></div>
        <div class="dk-c"><small>Owed to suppliers</small><b>${R0(k.owed)}</b><span>${k.nextDue ? 'next due ' + E(new Date(k.nextDue).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })) : 'nothing due'}</span></div></div>
      ${b.demand.length ? `<div class="dk-c" style="margin-top:18px;padding:20px 24px"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"><h2 style="margin:0;font-size:19px">Expected demand · next 2 weeks</h2><span style="font-size:13.5px;color:#515154">From your own bills</span></div>
        <div class="dk-tw"><table class="dk-t" style="min-width:640px"><thead><tr><th>Medicine</th><th>Usual</th><th>Expected</th><th>In stock</th><th class="r">Suggested</th></tr></thead><tbody>${b.demand.map(d => `<tr><td><b>${E(d.name)}</b></td><td>${d.usual}</td><td><span class="dk-pl a">${d.expected} · ${d.ratio}× usual</span></td><td>${d.qty}</td><td class="r"><b>${d.suggest ? 'Order ' + d.suggest : 'Covered'}</b></td></tr>`).join('')}</tbody></table></div></div>` : ''}</div>`);
    host.querySelectorAll('[data-go]').forEach(x => x.onclick = () => { view = x.dataset.go === 'stock' ? 'dstock' : x.dataset.go; render() });
    };
  };
})();
