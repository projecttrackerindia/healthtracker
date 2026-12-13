/* Hospital campus, team scorecard and cashless cover (13 Dec 2026). Loaded by the partner portal after ptoday.js.
   Strict CSP: no inline handlers. Buttons carry data-pc and the one listener at the bottom runs them. */
(() => {
  'use strict';
  window.pcampus = true;
  const rs = n => '₹' + Number(n || 0).toLocaleString('en-IN');
  const KN = { hospital: 'Hospital', pharmacy: 'Pharmacy', lab: 'Lab' };
  const M = () => $('#main');
  const SC = { days: 30 };

  // ---- Hospital: units, today, add a unit, move between units, one bill for a patient ----------------------------------
  VIEWS.campus = async () => {
    M().innerHTML = head('Hospital', 'Your hospital, its own pharmacy and its own lab, on one page.') + '<div class="card" id="pcu">Loading…</div>';
    let d;
    try { d = await api('/campus') } catch (e) { if ($('#pcu')) $('#pcu').textContent = e.message; return }
    if (view !== 'campus' || !$('#pcu')) return;
    if (!d.campus) { $('#pcu').textContent = 'This store is not part of a hospital.'; return }
    const unit = u => `<div class="pcu-u${u.current ? ' on' : ''}"><div><small>${E(KN[u.kind] || u.kind)}${u.current ? ' · you are here' : ''}</small><b>${E(u.name)}</b>
      <span>${E(u.today.label)}: <b>${u.today.count}</b>${u.today.waiting ? ` · ${u.today.waiting} waiting` : ''} · collected ${rs(u.today.collected)}${u.today.due ? ` · <em>${rs(u.today.due)} due</em>` : ''}</span>
      ${u.missing.length ? `<span class="tag warn">Not live yet: ${E(u.missing.join(', '))}</span>` : (u.kind !== 'hospital' ? '<span class="tag ok">Live for families</span>' : '')}</div>
      ${u.current ? '' : `<button class="btn" data-pc="switch" data-id="${E(u.id)}">Work here</button>`}</div>`;
    $('#pcu').outerHTML = `<div class="card"><h3 style="margin-top:0">${E(d.hospital.name)} · today</h3><p class="sub">Collected ${rs(d.totals.collected)}${d.totals.due ? ` · ${rs(d.totals.due)} still due at the desk` : ''}</p>
      <div class="pcu">${d.units.map(unit).join('')}</div>
      ${d.canAdd.length ? `<div class="row" style="gap:8px;margin-top:12px;flex-wrap:wrap">${d.canAdd.map(a => `<button class="btn p" data-pc="add" data-k="${a.kind}">Add in-house ${E(a.label.toLowerCase())}</button>`).join('')}</div>` : ''}
      <p class="sub" style="margin-bottom:0">${E(d.hosting)}</p></div>
      <div class="card"><h3 style="margin-top:0">One bill for a patient</h3><p class="sub">Consult, tests and medicines at this hospital on one day. Each unit keeps its own lines for GST.</p>
      <form id="pcbf" class="row" style="gap:8px;align-items:flex-end;flex-wrap:wrap"><label>Patient's mobile<input id="pcbp" inputmode="numeric" maxlength="14" required></label><label>Day<input id="pcbd" type="date"></label><button class="btn p">Show bill</button></form><div id="pcbo"></div></div>`;
    $('#pcbf').addEventListener('submit', async e => {
      e.preventDefault();
      const q = new URLSearchParams({ phone: $('#pcbp').value }); if ($('#pcbd').value) q.set('day', $('#pcbd').value);
      try { billView(await api('/campus/bill?' + q)) } catch (x) { $('#pcbo').innerHTML = `<p class="msg on err">${E(x.message)}</p>` }
    });
  };
  const billView = b => {
    $('#pcbo').innerHTML = !b.sections.length ? '<p class="sub">Nothing for that number on that day.</p>' : `<div id="pcbill" class="pcbill"><h3>${E(b.hospital)}</h3><p class="sub">${E(b.day)} · patient ${E(b.phone)}</p>
      ${b.sections.map(s => `<div class="pcbs"><b>${E(s.unit)}</b>${s.gstin ? ` <small>GSTIN ${E(s.gstin)}</small>` : ''}${s.lines.map(l => `<div class="pcbl"><span>${E(l.what)}</span><span>${rs(l.amount)} ${l.paid ? `<small>paid${l.how ? ' · ' + E(l.how) : ''}</small>` : '<em>due</em>'}</span></div>`).join('')}</div>`).join('')}
      <div class="pcbl pcbt"><span>Total</span><span>${rs(b.total)}</span></div><div class="pcbl"><span>Paid</span><span>${rs(b.paid)}</span></div>${b.due ? `<div class="pcbl pcbt"><span>Due</span><span>${rs(b.due)}</span></div>` : ''}
      <p class="sub">${E(b.note)}</p></div><button class="btn" data-pc="print">Print</button>`;
  };

  // ---- Team scorecard --------------------------------------------------------------------------------------------------
  const cells = p => {
    const m = p.metrics || {}, out = [];
    const add = (k, v) => { if (v !== undefined && v !== null) out.push(`<span><small>${k}</small><b>${v}</b></span>`) };
    if (p.role === 'Doctor') { add('Seen', m.seen); add('Booked', m.booked); add('No-shows', m.noShow); add('Avg wait', m.waitMin != null ? m.waitMin + ' min' : '—'); add('Avg consult', m.consultMin != null ? m.consultMin + ' min' : '—'); add('Fees', rs(m.fees)); add('Reviews', m.reviews) }
    else if (p.role === 'Technician' || p.role === 'Delivery') { add('Jobs', m.jobs); add('Done', m.done); add('To the door', m.toDoorMin != null ? m.toDoorMin + ' min' : '—') }
    if (m.bills !== undefined) { add('Bills', m.bills); add('Sales', rs(m.sales)) }
    if (m.vitals !== undefined) add('Vitals taken', m.vitals);
    if (m.signed !== undefined) { add('Registered', m.registered); add('Signed', m.signed); add('Avg turnaround', m.tatHours != null ? m.tatHours + ' h' : '—') }
    return out.join('');
  };
  VIEWS.scorecard = async () => {
    M().innerHTML = head('Scorecard', 'What each person did, from the visits, bills and ratings the portal records.',
      `<div class="dk-seg">${[7, 30, 90].map(n => `<button class="${SC.days === n ? 'on' : ''}" data-pc="days" data-n="${n}">${n} days</button>`).join('')}</div>`) + '<div class="card" id="pcs">Loading…</div>';
    let d;
    try { d = await api('/team/scorecard?days=' + SC.days) } catch (e) { $('#pcs').textContent = e.message; return }
    if (view !== 'scorecard' || !$('#pcs')) return;
    const multi = d.units.length > 1;
    $('#pcs').innerHTML = !d.people.length ? 'Nobody on the team yet.' : d.people.map(p => `<div class="pcs-r${p.active ? '' : ' off'}"><div><b>${E(p.name)}</b> <small>${E(p.role)}${p.specialty ? ' · ' + E(p.specialty) : ''}${multi ? ' · ' + E(p.unit) : ''}${p.active ? '' : ' · turned off'}</small>
      <div>${p.rating != null ? `<span class="tag ok">${p.rating} ★ · ${p.ratingN} rating${p.ratingN === 1 ? '' : 's'}</span>` : '<span class="tag">No ratings yet</span>'}${p.verified === false ? ' <span class="tag warn">Registration not checked</span>' : ''}</div></div>
      <div class="pcs-m">${cells(p)}</div></div>`).join('') + `<p class="sub">${E(d.note)}</p>`;
  };

  // ---- Cashless cover the hospital accepts -----------------------------------------------------------------------------
  VIEWS.cover = async () => {
    M().innerHTML = head('Insurance', 'The insurers, TPAs and government schemes you take cashless. Families with that card see your hospital when they look for one near them.') + '<div class="card" id="pcv">Loading…</div>';
    let d;
    try { d = await api('/cover') } catch (e) { $('#pcv').textContent = e.message; return }
    if (view !== 'cover' || !$('#pcv')) return;
    const extra = d.insurers.filter(x => !d.insurerChoices.includes(x));
    const box = (name, v, on, label) => `<label class="pcv-c"><input type="checkbox" name="${name}" value="${E(v)}" ${on ? 'checked' : ''}> ${E(label || v)}</label>`;
    $('#pcv').innerHTML = `<form id="pcvf"><label class="pcv-c"><input type="checkbox" name="cashless" ${d.cashless || !d.insurers.length ? 'checked' : ''}> We offer cashless admission</label>
      <h3>Government schemes</h3><div class="pcv-g">${d.schemeChoices.map(x => box('s', x.id, d.schemes.includes(x.id), x.name)).join('')}</div>
      <h3>Insurers and TPAs</h3><div class="pcv-g">${d.insurerChoices.concat(extra).map(x => box('i', x, d.insurers.includes(x))).join('')}</div>
      <label style="margin-top:10px">Another insurer or TPA<input id="pcvx" maxlength="60" placeholder="As printed on the card"></label>
      <button class="btn p" style="margin-top:12px">Save</button></form>`;
    $('#pcvf').addEventListener('submit', async e => {
      e.preventDefault();
      const f = e.target, ins = [...f.querySelectorAll('[name=i]:checked')].map(x => x.value), more = $('#pcvx').value.trim();
      if (more) ins.push(more);
      try { await api('/cover', { method: 'PUT', body: { insurers: ins, schemes: [...f.querySelectorAll('[name=s]:checked')].map(x => x.value), cashless: f.querySelector('[name=cashless]').checked } }); toast('Saved'); VIEWS.cover() }
      catch (x) { toast(x.message) }
    });
  };

  document.addEventListener('click', async e => {
    const b = e.target.closest && e.target.closest('[data-pc]'); if (!b) return;
    const a = b.dataset.pc;
    if (a === 'days') { SC.days = +b.dataset.n; VIEWS.scorecard(); return }
    if (a === 'print') { window.print(); return }
    if (a === 'add') {
      b.disabled = true;
      try { const r = await api('/campus/units', { method: 'POST', body: { kind: b.dataset.k } }); toast(r.next); VIEWS.campus() } catch (x) { toast(x.message); b.disabled = false }
      return;
    }
    if (a === 'switch') {
      b.disabled = true;
      try { await api('/campus/switch', { method: 'POST', body: { storeId: b.dataset.id } }); ME = await api('/me'); view = 'today'; render(); if (typeof load === 'function') load() }
      catch (x) { toast(x.message); b.disabled = false }
    }
  });

  const css = document.createElement('style');
  css.textContent = `.pcu{display:grid;gap:10px}.pcu-u{display:flex;justify-content:space-between;align-items:center;gap:12px;border:1px solid #E3E7EE;border-radius:14px;padding:12px 14px}
.pcu-u.on{border-color:#0F766E;background:#F0FDFA}.pcu-u small{display:block;color:#646D7E}.pcu-u b{display:block}.pcu-u span{display:block;font-size:13.5px;margin-top:2px}.pcu-u em{color:#B45309;font-style:normal}
.pcbill{border:1px solid #E3E7EE;border-radius:12px;padding:14px;margin:12px 0}.pcbs{margin:10px 0}.pcbl{display:flex;justify-content:space-between;gap:12px;padding:4px 0;font-size:14px}.pcbl em{color:#B45309;font-style:normal}.pcbt{font-weight:700;border-top:1px solid #E3E7EE}
.pcs-r{display:flex;justify-content:space-between;gap:14px;padding:12px 0;border-bottom:1px solid #EEF1F5;flex-wrap:wrap}.pcs-r.off{opacity:.6}.pcs-m{display:flex;gap:14px;flex-wrap:wrap}.pcs-m span{display:flex;flex-direction:column;min-width:70px}.pcs-m small{color:#646D7E;font-size:12px}
.pcv-g{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:6px}.pcv-c{display:flex;gap:8px;align-items:center;font-size:14px}
@media print{body *{visibility:hidden}#pcbill,#pcbill *{visibility:visible}#pcbill{position:absolute;inset:0;border:0}}`;
  document.head.appendChild(css);
  if (typeof ME !== 'undefined' && ME) render();
})();
