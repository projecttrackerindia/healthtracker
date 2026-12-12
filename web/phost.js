/* Host mode for the partner portal (13 Dec 2026): medical shops and labs go online and new orders ring them,
   like a driver taking rides. Loaded after the portal's main script and pdesk.js; uses its globals
   ($, E, api, toast, VIEWS, ME, view, render, head, beep, ringStart, ringStop, RINGON).

   One poll does everything: while the shop is online, the open screen sends a heartbeat every 15 s (every 3 s while
   something is ringing) and the answer says what is ringing. The ringing sheet is the same on every page.
   Layout rules: every card is drawn at its final size before data arrives, numbers use tabular figures, nothing is
   cut off, and the ringing sheet scrolls inside itself on a small phone. */
(function () {
  'use strict';
  const R0 = n => '₹' + Math.round(Number(n || 0)).toLocaleString('en-IN');
  const isHost = () => ME && ME.store && (ME.store.kind === 'pharmacy' || ME.store.kind === 'lab') && !['tech', 'delivery'].includes(ME.user.role);
  const LAB = () => ME && ME.store && ME.store.kind === 'lab';
  const clock = t => new Date(t * 1000).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', hour12: true }).replace(' ', ' ').toUpperCase();
  const hhmm = s => { const [h, m] = (s || '0:0').split(':').map(Number); return new Date(2000, 0, 1, h, m).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', hour12: true }).toUpperCase() };
  const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  let H = null, BEAT = null, OFFERS = [], DECL = null, HTMR = null;

  /* ---------- styles ---------- */
  const css = document.createElement('style');
  css.textContent = `
  .hs{display:grid;grid-template-columns:minmax(0,1.85fr) minmax(300px,1fr);gap:18px;align-items:start}
  .hs .col{display:flex;flex-direction:column;gap:18px;min-width:0}
  .hs .cd{background:var(--card);border-radius:28px;box-shadow:0 1px 0 rgba(0,0,0,.03),0 12px 32px -18px rgba(15,25,20,.22);padding:22px 24px;min-width:0}
  .hs h3{margin:0;font-size:19px;letter-spacing:-.02em;font-weight:700}
  .hs .sub{color:var(--mute);font-size:14px;margin-top:2px}
  .hhero{position:relative;overflow:hidden;border-radius:30px;padding:22px 24px;color:#fff;background:radial-gradient(120% 140% at 0% 0%,#123a2a 0%,#0c1714 55%,#070b0a 100%);display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:14px;align-items:center;min-height:164px}
  .hhero.off{background:radial-gradient(120% 140% at 0% 0%,#2a2f3a 0%,#14171d 60%,#0b0d10 100%)}
  .hhero.pause{background:radial-gradient(120% 140% at 0% 0%,#3a2c10 0%,#17120a 60%,#0b0906 100%)}
  .hhero.lab{background:radial-gradient(120% 140% at 0% 0%,#0f3a37 0%,#0b1716 55%,#060b0b 100%)}
  .hhero .glow{position:absolute;inset:-40% auto auto -10%;width:340px;height:340px;border-radius:50%;background:radial-gradient(closest-side,rgba(34,197,94,.28),transparent);pointer-events:none;animation:hglow 4s ease-in-out infinite}
  .hhero.off .glow,.hhero.pause .glow{display:none}
  @keyframes hglow{50%{transform:scale(1.12);opacity:.7}}
  .hhero .top{display:flex;gap:16px;align-items:center;position:relative;min-width:0}
  .hpow{flex:none;width:64px;height:64px;border-radius:22px;border:0;display:grid;place-items:center;background:#16A34A;color:#fff;cursor:pointer;box-shadow:0 10px 30px -8px rgba(34,197,94,.7);transition:transform .15s,background .2s}
  .hpow:active{transform:scale(.94)}.hhero.off .hpow{background:#3a404c;box-shadow:none}.hhero.pause .hpow{background:#D97706;box-shadow:0 10px 30px -8px rgba(217,119,6,.6)}.hhero.lab:not(.off):not(.pause) .hpow{background:#2E6BF0;box-shadow:0 10px 30px -8px rgba(20,184,166,.7)}
  .hhero .eb{font-size:12.5px;font-weight:700;letter-spacing:.08em;color:#86EFAC;text-transform:uppercase}.hhero.off .eb{color:#A1A1AA}.hhero.pause .eb{color:#FCD34D}.hhero.lab .eb{color:#9FB8F5}
  .hhero h2{margin:2px 0 0;font-size:30px;letter-spacing:-.03em;line-height:1.1;font-weight:700}
  .hchips{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px;position:relative}
  .hchip{border:0;border-radius:999px;min-height:36px;padding:0 15px;font-weight:600;font-size:14px;background:rgba(255,255,255,.1);color:#fff;cursor:pointer;transition:background .15s}
  .hchip:hover{background:rgba(255,255,255,.18)}.hchip.go{background:#fff;color:#0c1714}
  .htile{position:relative;background:rgba(255,255,255,.07);border:1px solid rgba(255,255,255,.08);border-radius:20px;padding:14px 16px;min-width:150px}
  .htile span{display:block;font-size:13px;color:rgba(255,255,255,.66)}.htile b{display:block;font-size:28px;letter-spacing:-.02em;font-variant-numeric:tabular-nums;line-height:1.15}
  .htile small{display:block;font-size:12.5px;color:rgba(255,255,255,.6);margin-top:2px;line-height:1.35}
  .hbar{height:6px;border-radius:3px;background:rgba(255,255,255,.14);margin-top:10px;overflow:hidden}.hbar i{display:block;height:6px;border-radius:3px;background:#16A34A;transition:width .4s}
  .hring{border:2px solid #16A34A;box-shadow:0 0 0 6px rgba(34,197,94,.1),0 20px 40px -22px rgba(22,101,52,.5);animation:hpulse 1.6s ease-in-out infinite}
  .hring.lab{border-color:#2E6BF0;box-shadow:0 0 0 6px rgba(20,184,166,.1)}
  @keyframes hpulse{50%{box-shadow:0 0 0 12px rgba(34,197,94,.04),0 20px 40px -22px rgba(22,101,52,.5)}}
  .hring .hd{display:flex;gap:14px;align-items:center}.hring .bell{flex:none;width:44px;height:44px;border-radius:14px;background:#E8F7EE;color:#16A34A;display:grid;place-items:center}
  .hring.lab .bell{background:#E6F7F5;color:#1A4FC4}
  .hring h3{font-size:22px}.hring .cnt{margin-left:auto;flex:none;position:relative;width:86px;height:86px}
  .hring .cnt svg{position:absolute;inset:0}.hring .cnt b{position:absolute;inset:0;display:grid;place-items:center;font-size:26px;font-weight:700;font-variant-numeric:tabular-nums;letter-spacing:-.02em}
  .hring .bd{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(220px,1fr);gap:18px;margin-top:16px}
  .hln{display:flex;justify-content:space-between;gap:12px;padding:11px 0;border-top:1px solid var(--line);font-size:15.5px}.hln:first-child{border:0}
  .hln em{font-style:normal;font-weight:600;color:#8A4B00}
  .hln .tg{display:inline-block;margin-left:6px;font-size:12px;font-weight:700;border-radius:999px;padding:2px 8px;background:#FFF4E0;color:#8A4B00;vertical-align:1px}
  .hval{background:var(--soft);border-radius:22px;padding:16px 18px}.hval span{color:var(--mute);font-size:13.5px}.hval b{display:block;font-size:32px;letter-spacing:-.03em;font-variant-numeric:tabular-nums}
  .hval .rc{color:#116634;font-weight:700;font-size:15px}.hring.lab .hval .rc{color:#163E92}.hval small{display:block;color:var(--mute);font-size:13.5px;margin-top:8px;line-height:1.4}
  .hact{display:flex;gap:10px;margin-top:18px;flex-wrap:wrap}
  .hbtn{border:0;border-radius:999px;min-height:52px;padding:0 22px;font-weight:600;font-size:16px;cursor:pointer;background:var(--soft);color:var(--ink)}
  .hbtn.ok{flex:1;min-width:220px;background:linear-gradient(180deg,#22A04B,#116634);color:#fff;font-size:17px;box-shadow:0 12px 26px -12px rgba(21,128,61,.7)}
  .hbtn.ok.lab{background:linear-gradient(180deg,#1D5BD8,#163E92);box-shadow:0 12px 26px -12px rgba(15,118,110,.7)}
  .hbtn:disabled{opacity:.55}
  .hwhy[hidden],#hsheet .why[hidden]{display:none!important}
  .hwhy{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}.hwhy button{border:1px solid var(--line);background:var(--card);border-radius:999px;min-height:40px;padding:0 15px;font-weight:600;font-size:14px;cursor:pointer;color:var(--ink)}
  .hrow{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 0;border-top:1px solid var(--line)}.hrow:first-of-type{border-top:0}
  .hrow .l{min-width:0;flex:1}.hrow .l b{display:block;font-size:15.5px}.hrow .l small{display:block;color:var(--mute);font-size:13.5px;line-height:1.35}
  .hst{font-size:12.5px;font-weight:700;border-radius:999px;padding:4px 10px;white-space:nowrap;flex:none}
  .hst.w{background:#FFF4E0;color:#8A4B00}.hst.p{background:#F1ECFF;color:#6D28D9}.hst.b{background:#E8F0FF;color:#1D4ED8}.hst.g{background:#E7F6EC;color:#116634}.hst.r{background:#FDECEA;color:#B42318}.hst.n{background:var(--soft);color:var(--mute)}
  .hsw{flex:none;position:relative;width:52px;height:32px;border-radius:999px;border:0;background:#D4D4D8;cursor:pointer;transition:background .2s}
  .hsw::after{content:'';position:absolute;top:3px;left:3px;width:26px;height:26px;border-radius:50%;background:#fff;box-shadow:0 2px 6px rgba(0,0,0,.2);transition:transform .2s cubic-bezier(.2,.8,.2,1)}
  .hsw[aria-checked=true]{background:#16A34A}.hsw[aria-checked=true]::after{transform:translateX(20px)}.hsw:disabled{opacity:.5;cursor:default}
  .hstep{flex:none;display:flex;align-items:center;gap:4px;background:var(--soft);border-radius:999px;padding:3px}
  .hstep button{width:32px;height:32px;border-radius:50%;border:0;background:var(--card);font-size:18px;font-weight:600;cursor:pointer;color:var(--ink)}
  .hstep b{min-width:56px;text-align:center;font-variant-numeric:tabular-nums;font-size:15px}
  .hhrs{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px;align-items:center}
  .hhrs input[type=time]{width:150px;flex:none;margin:0;border:0;background:var(--soft);border-radius:999px;min-height:38px;padding:0 12px;font:inherit;font-size:14.5px;color:var(--ink)}
  .hday{border:0;border-radius:999px;min-width:44px;min-height:36px;padding:0 10px;font-weight:600;font-size:13.5px;background:var(--soft);color:var(--mute);cursor:pointer}
  .hday[aria-pressed=true]{background:#DCFCE7;color:#116634}
  .hlock{font-size:12.5px;font-weight:700;border-radius:999px;padding:4px 10px;background:#E8F0FF;color:#1D4ED8;flex:none}
  .hmap{position:relative;height:220px;border-radius:22px;overflow:hidden;margin-top:14px;background:linear-gradient(160deg,#EEF3F1,#E3EAE7)}
  .hmap svg{position:absolute;inset:0;width:100%;height:100%}
  .hmap .me{position:absolute;left:50%;top:50%;width:40px;height:40px;margin:-20px 0 0 -20px;border-radius:13px;display:grid;place-items:center;background:#16A34A;box-shadow:0 0 0 6px rgba(22,163,74,.18)}
  .hmap .me img{width:26px;height:26px}
  .hweek{display:grid;grid-template-columns:repeat(7,1fr);gap:10px;align-items:end;height:118px;margin-top:16px}
  .hweek div{display:flex;flex-direction:column;align-items:stretch;gap:6px;height:100%;justify-content:flex-end;min-width:0}
  .hweek i{display:block;border-radius:12px;background:#BBF7D0;min-height:6px;transition:height .4s}.hweek .t i{background:linear-gradient(180deg,#22A04B,#116634)}
  .hweek span{text-align:center;font-size:12.5px;color:var(--mute)}
  .hpay b{display:block;font-size:34px;letter-spacing:-.03em;font-variant-numeric:tabular-nums;margin-top:6px}
  .hlive{display:inline-flex;align-items:center;gap:8px;font-weight:600;font-size:14px;color:#116634;background:#E7F6EC;border-radius:999px;min-height:34px;padding:0 14px;white-space:nowrap}
  .hlive i{width:8px;height:8px;border-radius:50%;background:#16A34A;box-shadow:0 0 0 4px rgba(34,197,94,.2)}
  .hlive.off{color:var(--mute);background:var(--soft)}.hlive.off i{background:#A1A1AA;box-shadow:none}
  .hsk{border-radius:22px;background:linear-gradient(90deg,var(--soft),rgba(0,0,0,.02),var(--soft));background-size:200% 100%;animation:hsk 1.2s linear infinite}
  @keyframes hsk{to{background-position:-200% 0}}
  .hnot{display:flex;gap:12px;align-items:center;background:#FFF8EB;border-radius:20px;padding:12px 14px;margin-bottom:0}.hnot b{display:block;font-size:14.5px}.hnot small{color:#7A5A1B;font-size:13.5px}
  .hstats{display:none}
  nav button[data-v=host] .hdot{position:absolute;top:5px;right:5px;width:9px;height:9px;border-radius:50%;background:#16A34A;box-shadow:0 0 0 3px var(--card)}
  nav button[data-v=host] .hdot.p{background:#F59E0B}
  /* the ringing sheet, on every page */
  #hsheet{position:fixed;inset:0;z-index:320;display:grid;align-items:end;justify-items:center;background:rgba(6,10,20,.5);backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);animation:hfade .2s ease}
  @keyframes hfade{from{opacity:0}}
  #hsheet .wrap{position:relative;width:min(460px,100%)}
  #hsheet .sh{position:relative;width:100%;max-height:calc(100dvh - 24px);overflow-y:auto;overscroll-behavior:contain;border-radius:32px 32px 0 0;padding:34px 20px calc(18px + env(safe-area-inset-bottom));color:#fff;
   background:radial-gradient(120% 70% at 0% 0%,#1E3A8A 0%,#0F1B3D 45%,#0A1128 100%);box-shadow:0 -20px 60px rgba(0,0,0,.4);animation:hup .35s cubic-bezier(.2,.8,.2,1)}
  @media (min-width:700px){#hsheet{align-items:center}#hsheet .sh{border-radius:32px;padding-bottom:20px}}
  @keyframes hup{from{transform:translateY(40px);opacity:0}}
  #hsheet .bel{position:absolute;z-index:2;top:-22px;left:50%;margin-left:-23px;width:46px;height:46px;border-radius:50%;background:#16A34A;display:grid;place-items:center;box-shadow:0 0 0 5px #0F1B3D,0 0 0 9px rgba(34,197,94,.35);animation:hbell 1s ease-in-out infinite}
  #hsheet.lab .bel{background:#1A4FC4;box-shadow:0 0 0 5px #0F1B3D,0 0 0 9px rgba(20,184,166,.35)}
  @media (min-width:700px){#hsheet .bel{top:14px;left:auto;right:auto;margin:0;position:static;display:none}}
  @keyframes hbell{0%,100%{transform:rotate(0)}20%{transform:rotate(-14deg)}40%{transform:rotate(12deg)}60%{transform:rotate(-8deg)}}
  #hsheet .tp{display:flex;gap:12px;align-items:flex-start}
  #hsheet .eb{font-size:12.5px;font-weight:700;letter-spacing:.08em;color:#86EFAC;text-transform:uppercase;line-height:1.35}#hsheet.lab .eb{color:#9FB8F5}
  #hsheet .amt{font-size:34px;font-weight:700;letter-spacing:-.03em;font-variant-numeric:tabular-nums;margin-top:4px}
  #hsheet .rc{color:rgba(255,255,255,.75);font-size:14.5px}
  #hsheet .cnt{margin-left:auto;flex:none;position:relative;width:104px;height:104px}#hsheet .cnt svg{position:absolute;inset:0}
  #hsheet .cnt b{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;font-size:34px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1}
  #hsheet .cnt small{font-size:10.5px;font-weight:700;letter-spacing:.1em;color:rgba(255,255,255,.7);margin-top:4px}
  #hsheet .it{display:flex;justify-content:space-between;gap:10px;background:rgba(255,255,255,.07);border-radius:16px;padding:12px 14px;margin-top:8px;font-size:15.5px}
  #hsheet .it em{font-style:normal;font-weight:700}
  #hsheet .meta{display:flex;flex-wrap:wrap;gap:6px 16px;margin-top:12px;color:rgba(255,255,255,.75);font-size:14px}
  #hsheet .note{margin-top:10px;background:rgba(255,255,255,.07);border-radius:16px;padding:10px 14px;font-size:13.5px;color:rgba(255,255,255,.8);line-height:1.4}
  #hsheet .bt{display:flex;gap:10px;margin-top:16px}
  #hsheet .no{flex:1;min-height:56px;border:0;border-radius:20px;background:rgba(255,255,255,.1);color:#fff;font-size:16.5px;font-weight:600;cursor:pointer}
  #hsheet .go{flex:2;min-height:56px;border:0;border-radius:20px;background:#16A34A;color:#fff;font-size:18px;font-weight:700;cursor:pointer;box-shadow:0 12px 30px -10px rgba(34,197,94,.7)}
  #hsheet.lab .go{background:#1A4FC4;box-shadow:0 12px 30px -10px rgba(20,184,166,.7)}
  #hsheet .why{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}#hsheet .why button{border:0;border-radius:999px;min-height:40px;padding:0 14px;background:rgba(255,255,255,.12);color:#fff;font-weight:600;font-size:14px;cursor:pointer}
  #hsheet .ft{text-align:center;color:rgba(255,255,255,.6);font-size:13px;margin-top:12px;line-height:1.4}
  #hsheet .snd{border:0;border-radius:999px;min-height:32px;padding:0 12px;background:rgba(255,255,255,.12);color:#fff;font-weight:600;font-size:13px;cursor:pointer;margin-top:10px}
  #hsheet .more{color:rgba(255,255,255,.7);font-size:13px;margin-top:8px}
  @media (max-width:1100px){.hs{grid-template-columns:minmax(0,1fr)}.hhero{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}.hhero .top{grid-column:1/-1}}
  @media (max-width:860px){.hring .bd{grid-template-columns:minmax(0,1fr)}.hs .cd{padding:18px;border-radius:24px}.hhero{padding:18px;border-radius:26px}.hhero h2{font-size:25px}.htile{min-width:0}.htile b{font-size:24px}}
  @media (max-width:420px){.hhero .hpow{width:54px;height:54px;border-radius:18px}.hchip{padding:0 12px;font-size:13.5px}.hact .hbtn{flex:1}.hbtn.ok{min-width:0}}
  `;
  document.head.appendChild(css);

  /* ---------- icons ---------- */
  const IC = {
    pow: '<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M12 3v8"/><path d="M6.3 6.8a8 8 0 1 0 11.4 0"/></svg>',
    bell: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 0 1-3.4 0"/></svg>',
    pin: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="vertical-align:-2px"><path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/></svg>',
    ck: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-4px;margin-right:6px"><path d="M5 12.5l4.2 4.2L19 7"/></svg>'
  };

  /* ---------- helpers ---------- */
  const ring = (left, win, r, stroke, color) => {
    const C = 2 * Math.PI * r, off = C * (1 - Math.max(0, left) / Math.max(1, win)), s = 2 * r + stroke;
    return `<svg viewBox="0 0 ${s} ${s}"><circle cx="${s / 2}" cy="${s / 2}" r="${r}" fill="none" stroke="rgba(112,122,142,.22)" stroke-width="${stroke}"/><circle class="arc" cx="${s / 2}" cy="${s / 2}" r="${r}" fill="none" stroke="${color}" stroke-width="${stroke}" stroke-linecap="round" stroke-dasharray="${C.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}" transform="rotate(-90 ${s / 2} ${s / 2})" style="transition:stroke-dashoffset 1s linear"/></svg>`
  };
  const stCls = s => ({ checking: 'w', packing: 'w', confirmed: 'b', assigned: 'b', en_route: 'b', arrived: 'b', out: 'b', collected: 'p', processing: 'p', delivered: 'g', ready: 'g', cancelled: 'r' })[s] || 'n';
  const eyebrow = o => {
    if (o.kind === 'lab') return o.slot ? 'Home collection · ' + o.slot : 'Lab visit';
    if (o.erx) return 'New order · Rx signed by doctor';
    if (o.items.some(i => i.rx)) return o.rxShared ? 'New order · prescription attached' : 'New order · Rx needed';
    return 'New order';
  };
  const itemsHtml = (o, cls) => o.items.map(i => `<div class="${cls}"><span>${E(i.name)}${o.kind === 'lab' ? '' : ' × ' + (i.qty || 1)}${cls === 'hln' && i.rx ? '<span class="tg">Rx</span>' : ''}</span>${o.kind === 'lab' ? (i.fasting ? '<em>12 h fasting</em>' : '') : (cls === 'it' ? (i.rx ? '<em>Rx</em>' : '') : `<b>${R0((i.price || 0) * (i.qty || 1))}</b>`)}</div>`).join('');

  /* ---------- the page ---------- */
  VIEWS.host = () => {
    const lab = LAB();
    $('#main').innerHTML = head('Host mode', lab ? 'Go online to receive home-collection bookings near you. Each one rings for 60 seconds.' : 'Go online to receive medicine orders near you. Each one rings for 45 seconds.',
      `<span class="hlive off" id="hlive"><i></i><span>Checking…</span></span>`) +
      `<div class="hs" id="hs"><div class="col"><div class="hhero hsk" style="min-height:164px"></div><div class="cd hsk" style="height:210px"></div><div class="cd hsk" style="height:180px"></div></div><div class="col"><div class="cd hsk" style="height:300px"></div><div class="cd hsk" style="height:380px"></div></div></div>`;
    loadPage();
  };

  async function loadPage() {
    try { H = await api('/host'); } catch (e) { if (view === 'host') $('#hs').innerHTML = `<div class="empty">${E(e.message)}</div>`; return }
    OFFERS = H.offers || [];
    if (view === 'host') draw();
    schedule();
  }

  function heroHtml() {
    const s = H.settings, lab = H.kind === 'lab', st = H.state;
    const cls = st === 'offline' || st === 'legacy' ? 'off' : (st === 'paused' || st === 'closed' || st === 'busy') ? 'pause' : '';
    const word = lab ? 'bookings' : 'orders';
    const title = { online: `Receiving ${word}`, busy: 'Full right now', paused: 'Paused', closed: 'Closed for now', offline: "You're offline", legacy: "You're offline" }[st] || '';
    const eb = st === 'online' ? `Host mode · online since ${clock(s.since || H.now || Date.now() / 1000)}`
      : st === 'busy' ? `${H.working} open ${word} · new ones wait`
      : st === 'paused' ? `Back at ${clock(s.pausedUntil)}`
      : st === 'closed' ? `Opens at ${hhmm(s.hours.from)} by your hours`
      : `Go online to receive ${word} nearby`;
    const chips = st === 'online' || st === 'busy'
      ? `<button class="hchip" data-p="15">Pause 15 min</button><button class="hchip" data-p="60">Pause 1 h</button><button class="hchip" data-p="today">Close today</button>`
      : st === 'paused' || st === 'closed' ? `<button class="hchip go" data-p="0">Resume now</button><button class="hchip" data-off="1">Go offline</button>`
      : `<button class="hchip go" data-on="1">Go online</button>`;
    const pct = Math.min(100, Math.round(100 * H.working / Math.max(1, s.busyAt)));
    return `<div class="hhero ${cls} ${lab ? 'lab' : ''}" id="hhero"><div class="glow"></div>
      <div class="top"><button class="hpow" id="hpow" aria-label="${st === 'online' || st === 'busy' || st === 'paused' ? 'Go offline' : 'Go online'}">${IC.pow}</button>
      <div style="min-width:0"><div class="eb">${E(eb)}</div><h2>${E(title)}</h2><div class="hchips">${chips}</div></div></div>
      <div class="htile"><span>Capacity</span><b>${H.working} of ${s.busyAt}</b><small>open ${word} · full at ${s.busyAt}</small><div class="hbar"><i style="width:${pct}%;${pct >= 100 ? 'background:#F59E0B' : ''}"></i></div></div>
      <div class="htile"><span>Answer time today</span><b>${H.answerToday != null ? H.answerToday + ' s' : '—'}</b><small>${H.acceptRate != null ? 'accept rate ' + H.acceptRate + '%' : 'no rings yet'}${H.missedToday ? ' · ' + H.missedToday + ' missed' : ''}</small></div></div>`;
  }

  function ringCard(o) {
    const lab = o.kind === 'lab';
    return `<div class="cd hring ${lab ? 'lab' : ''}" data-oid="${E(o.id)}"><div class="hd"><div class="bell">${IC.bell}</div><div style="min-width:0"><h3>New ${lab ? 'booking' : 'order'} #${E(o.id)} · ringing</h3>
      <div class="sub">${E(eyebrow(o))}${o.erx ? ' · Dr ' + E(o.erx.doctor) + (o.erx.regNo ? ', ' + E(o.erx.regNo) : '') : ''}</div></div>
      <div class="cnt">${ring(o.left, o.window, 36, 8, lab ? '#2E6BF0' : '#16A34A')}<b class="hleft">${o.left}s</b></div></div>
      <div class="bd"><div>${itemsHtml(o, 'hln')}${!lab && o.fee ? `<div class="hln"><span>Delivery${o.area ? ' to ' + E(o.area) : ''}${o.km < 50 ? ', ' + o.km + ' km' : ''}</span><b>${R0(o.fee)}</b></div>` : ''}</div>
      <div class="hval"><span>${lab ? 'Booking' : 'Order'} value</span><b>${R0(o.total)}</b><div class="rc">You receive ${R0(o.receive)}</div>
      <small>${E([o.payment === 'cod' ? (lab ? 'Pay at collection' : 'Cash on delivery') : 'Paid online', lab ? (o.freeTech ? o.freeTech + ' is free' : 'No technician free yet') : (o.km < 50 ? o.km + ' km away' : '')].filter(Boolean).join(' · '))}</small></div></div>
      <div class="hact"><button class="hbtn" data-no="${E(o.id)}">Decline</button><button class="hbtn ok ${lab ? 'lab' : ''}" data-ok="${E(o.id)}">${IC.ck}${lab ? 'Accept booking' : 'Accept and start packing'}</button></div>
      <div class="hwhy" hidden data-why="${E(o.id)}">${Object.entries(H.reasons).filter(([k]) => lab ? k !== 'no_stock' : k !== 'no_tech').map(([k, v]) => `<button data-r="${k}">${E(v)}</button>`).join('')}</div></div>`;
  }

  function settingsHtml() {
    const s = H.settings, ed = H.canEdit, lab = H.kind === 'lab';
    const sw = (k, on) => `<button class="hsw" role="switch" aria-checked="${!!on}" data-sw="${k}" ${ed ? '' : 'disabled'} aria-label="${k}"></button>`;
    const step = (k, v, unit) => ed ? `<div class="hstep"><button data-st="${k}" data-d="-1" aria-label="Less">−</button><b>${v}${unit}</b><button data-st="${k}" data-d="1" aria-label="More">+</button></div>` : `<b>${v}${unit}</b>`;
    const days = (s.hours.days || []);
    return `<div class="cd"><h3>Host settings</h3>${ed ? '' : '<div class="sub">Only the owner or a manager can change these.</div>'}
      <div class="hrow"><div class="l"><b>Auto-accept</b><small>${s.autoAccept ? `${lab ? 'Bookings' : 'Orders'} under ${R0(s.autoAccept)}${lab ? '' : ' with every item in stock'}` : 'Off · every order rings for a person'}</small></div>${s.autoAccept && ed ? step('autoAccept', R0(s.autoAccept), '') : ''}${sw('auto', s.autoAccept > 0)}</div>
      <div class="hrow"><div class="l"><b>Ring on every device</b><small>${s.ringAll ? 'Counter screen and every phone with notifications on' : 'Only the open counter screen rings'}</small></div>${sw('ringAll', s.ringAll)}</div>
      <div class="hrow"><div class="l"><b>Service radius</b><small>${lab ? 'Home collections' : 'Orders'} within ${s.radiusKm} km of the ${lab ? 'lab' : 'shop'}</small></div>${step('radiusKm', s.radiusKm, ' km')}</div>
      ${ME.store && ME.store.lat != null && typeof umapSpec === 'function' ? `<div class="bmap" style="height:180px;margin:2px 0 12px" ${umapSpec({ k: 'radius', p: [[+ME.store.lat, +ME.store.lng, lab ? 'lab' : 'pharmacy', '', ME.store.name]], ci: [+ME.store.lat, +ME.store.lng, s.radiusKm * 1000], refit: 1, i: 1 })}></div>` : ''}
      <div class="hrow"><div class="l"><b>Full at</b><small>Stop new ${lab ? 'bookings' : 'orders'} at ${s.busyAt} open</small></div>${step('busyAt', s.busyAt, '')}</div>
      <div class="hrow" style="display:block"><div style="display:flex;justify-content:space-between;gap:12px;align-items:center"><div class="l"><b>Opening hours</b><small>${H.open24 ? 'Open 24 hours' : `${hhmm(s.hours.from)} to ${hhmm(s.hours.to)} · goes offline by itself`}</small></div></div>
        ${ed && !H.open24 ? `<div class="hhrs"><input type="time" id="hfrom" value="${E(s.hours.from)}" aria-label="Opens"><span class="sub" style="margin:0">to</span><input type="time" id="hto" value="${E(s.hours.to)}" aria-label="Closes"></div>
        <div class="hhrs">${DAYS.map((d, i) => `<button class="hday" data-day="${i}" aria-pressed="${days.includes(i)}">${d}</button>`).join('')}</div>` : ''}</div>
      ${lab ? '' : `<div class="hrow"><div class="l"><b>Schedule H1 and X</b><small>H1 always rings for your pharmacist · X is counter only, never online</small></div><span class="hlock">Locked</span></div>`}</div>`;
  }

  function demandHtml() {
    const d = H.demand || { cells: [] }, lab = H.kind === 'lab';
    const blobs = d.cells.map(c => `<circle cx="${(c.x * 100).toFixed(1)}%" cy="${(c.y * 100).toFixed(1)}%" r="${(26 + 34 * c.w).toFixed(0)}" fill="url(#hg)" opacity="${(.35 + .6 * c.w).toFixed(2)}"/>`).join('');
    return `<div class="cd"><div style="display:flex;justify-content:space-between;gap:10px;align-items:center"><h3>Demand near you</h3>${d.peak ? `<span class="hst w">${E(d.peak)}</span>` : ''}</div>
      <div class="hmap"><svg viewBox="0 0 400 220" preserveAspectRatio="none" aria-hidden="true"><defs><radialGradient id="hg"><stop offset="0" stop-color="#EF4444" stop-opacity=".55"/><stop offset="1" stop-color="#EF4444" stop-opacity="0"/></radialGradient></defs>
      <path d="M-10 160 C80 120 160 190 260 140 S380 90 420 110" stroke="#fff" stroke-width="12" fill="none" opacity=".9"/><path d="M120 -10 C140 60 90 140 150 240" stroke="#fff" stroke-width="9" fill="none" opacity=".9"/><path d="M280 -10 C300 80 330 150 300 240" stroke="#fff" stroke-width="7" fill="none" opacity=".8"/><path d="M-10 60 C100 70 220 40 420 70" stroke="#fff" stroke-width="6" fill="none" opacity=".7"/>
      </svg><svg aria-hidden="true">${blobs}<circle cx="50%" cy="50%" r="34%" fill="rgba(34,197,94,.06)" stroke="#16A34A" stroke-dasharray="4 5" stroke-width="1.5"/></svg><div class="me"><img src="/brand/svg/user-icon.svg" alt=""></div></div>
      <div class="sub" style="margin-top:10px">${d.cells.length ? `Areas with more ${lab ? 'bookings' : 'orders'} over the last two weeks, from Urban Health. No patient details are shown.` : `No ${lab ? 'bookings' : 'orders'} near you in the last two weeks yet. The map fills in as families order.`}</div></div>`;
  }

  function todayHtml() {
    const t = H.today, lab = H.kind === 'lab';
    return `<div class="cd"><div style="display:flex;justify-content:space-between;gap:10px;align-items:baseline;flex-wrap:wrap"><h3>${lab ? "Today's bookings" : "Today's orders"}</h3><span class="sub" style="margin:0">${t.done} done · ${R0(t.amount)}</span></div>
      ${t.rows.length ? t.rows.slice(0, 8).map(r => `<div class="hrow"><div class="l"><b>#${E(r.id)} · ${E(r.member)}</b><small>${r.slot ? E(r.slot) + ' · ' : ''}${r.items} ${lab ? 'test' : 'item'}${r.items === 1 ? '' : 's'} · ${R0(r.total)}</small></div><span class="hst ${stCls(r.status)}">${E(r.label)}${r.status === 'packing' && r.courier === 'uh' ? ' · rider coming' : ''}</span></div>`).join('')
      : `<div class="sub" style="margin-top:12px">Nothing accepted yet today. ${H.state === 'online' ? "You'll hear the next order the moment it arrives." : 'Go online to start receiving them.'}</div>`}</div>`;
  }

  function weekHtml() {
    const w = H.week, max = Math.max(1, ...w.map(x => x.amount)), tot = w.reduce((a, x) => a + x.amount, 0), n = w.reduce((a, x) => a + x.orders, 0);
    return `<div class="cd"><div style="display:flex;justify-content:space-between;gap:10px;align-items:baseline;flex-wrap:wrap"><h3>This week</h3><span class="sub" style="margin:0">${R0(tot)} · ${n} ${H.kind === 'lab' ? 'bookings' : 'orders'}</span></div>
      <div class="hweek">${w.map(x => `<div class="${x.today ? 't' : ''}" title="${E(x.day)}: ${R0(x.amount)} · ${x.orders}"><i style="height:${Math.max(6, Math.round(88 * x.amount / max))}px"></i><span>${x.today ? 'Today' : E(x.day)}</span></div>`).join('')}</div></div>`;
  }

  function payHtml() {
    const p = H.payout || {};
    const d = p.date ? new Date(p.date + 'T00:00:00').toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' }) : '';
    return `<div class="cd hpay"><div style="display:flex;justify-content:space-between;gap:10px;align-items:center"><h3>Next payout</h3>${d ? `<span class="hst g">${E(d)}</span>` : ''}</div>
      <b>${R0(p.amount)}</b><div class="sub">${p.bank ? 'To your bank ••' + E(p.bank) + ' · ' : ''}two working days after each order</div></div>`;
  }

  function notifHtml() {
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) return '';
    if (Notification.permission === 'granted' && localStorage.getItem('uh-host-push') === ME.store.id) return '';
    return `<div class="hnot" id="hnot"><div style="min-width:0;flex:1"><b>Ring this phone too</b><small>Orders ring even when this screen is closed or locked.</small></div><button class="btn p" id="hpush">Turn on</button></div>`;
  }

  function draw() {
    const el = $('#hs');
    if (!el || !H) return;
    const live = $('#hlive');
    if (live) {
      const on = H.state === 'online' || H.state === 'busy';
      live.className = 'hlive' + (on ? '' : ' off');
      live.innerHTML = `<i></i><span>${on ? `Live · ringing on ${H.devices} device${H.devices === 1 ? '' : 's'}` : H.state === 'paused' ? 'Paused' : H.state === 'closed' ? 'Closed' : 'Offline'}</span>`;
    }
    el.innerHTML = `<div class="col">${notifHtml()}${heroHtml()}${innerWidth > 860 ? OFFERS.filter(o => o.left > 0).map(ringCard).join('') : ''}${todayHtml()}${weekHtml()}</div>
      <div class="col">${demandHtml()}${settingsHtml()}${payHtml()}</div>`;
    wire(el);
  }

  function wire(el) {
    const act = async (p, body, method = 'POST') => { try { H = await api('/host' + p, { method, body }); OFFERS = H.offers || []; draw(); schedule(); decorate() } catch (e) { toast(e.message) } };
    const pow = el.querySelector('#hpow');
    if (pow) pow.onclick = () => { unlockAudio(); const on = ['online', 'busy', 'paused', 'closed'].includes(H.state); act('/online', { online: !on }, 'PUT').then(() => toast(on ? "You're offline. Orders go to other partners." : "You're online. New orders will ring here.")) };
    el.querySelectorAll('[data-p]').forEach(b => b.onclick = () => { const v = b.dataset.p; act('/pause', v === 'today' ? { today: true } : { minutes: +v }).then(() => toast(v === '0' ? 'Back online' : v === 'today' ? 'Closed for today' : `Paused for ${v === '60' ? '1 hour' : v + ' minutes'}`)) });
    el.querySelectorAll('[data-on]').forEach(b => b.onclick = () => { unlockAudio(); act('/online', { online: true }, 'PUT').then(() => toast("You're online. New orders will ring here.")) });
    el.querySelectorAll('[data-off]').forEach(b => b.onclick = () => act('/online', { online: false }, 'PUT'));
    // settings
    const cur = () => { const s = H.settings; return { autoAccept: s.autoAccept, ringAll: s.ringAll, radiusKm: s.radiusKm, busyAt: s.busyAt, hours: { ...s.hours } } };
    const save = b => { clearTimeout(HTMR); HTMR = setTimeout(() => act('/settings', b, 'PUT'), 250) };
    el.querySelectorAll('[data-sw]').forEach(b => b.onclick = () => {
      const k = b.dataset.sw, v = b.getAttribute('aria-checked') !== 'true', s = cur();
      b.setAttribute('aria-checked', v);
      if (k === 'auto') s.autoAccept = v ? (LAB() ? 3000 : 2000) : 0; else s[k] = v;
      H.settings = { ...H.settings, ...s }; save(s);
    });
    el.querySelectorAll('[data-st]').forEach(b => b.onclick = () => {
      const k = b.dataset.st, d = +b.dataset.d, s = cur();
      if (k === 'radiusKm') s.radiusKm = Math.max(1, Math.min(15, s.radiusKm + d));
      if (k === 'busyAt') s.busyAt = Math.max(1, Math.min(40, s.busyAt + d));
      if (k === 'autoAccept') s.autoAccept = Math.max(500, Math.min(20000, s.autoAccept + d * 500));
      H.settings = { ...H.settings, ...s }; draw(); save(s);
    });
    el.querySelectorAll('[data-day]').forEach(b => b.onclick = () => {
      const s = cur(), i = +b.dataset.day, set = new Set(s.hours.days); set.has(i) ? set.delete(i) : set.add(i);
      if (!set.size) return toast('Choose at least one day');
      s.hours.days = [...set].sort(); H.settings = { ...H.settings, ...s }; b.setAttribute('aria-pressed', set.has(i)); save(s);
    });
    ['hfrom', 'hto'].forEach(id => { const i = el.querySelector('#' + id); if (i) i.onchange = () => { const s = cur(); s.hours[id === 'hfrom' ? 'from' : 'to'] = i.value; save(s) } });
    const hp = el.querySelector('#hpush'); if (hp) hp.onclick = pushOn;
    wireOffers(el);
  }

  function wireOffers(el) {
    el.querySelectorAll('[data-ok]').forEach(b => b.onclick = () => answer(b.dataset.ok, true, b));
    el.querySelectorAll('[data-no]').forEach(b => b.onclick = () => { const w = el.querySelector(`[data-why="${b.dataset.no}"]`); if (w) { w.hidden = !w.hidden; DECL = w.hidden ? null : b.dataset.no } });
    el.querySelectorAll('[data-why] [data-r]').forEach(b => b.onclick = () => answer(b.closest('[data-why]').dataset.why, false, b, b.dataset.r));
  }

  async function answer(oid, ok, btn, reason) {
    if (btn) btn.disabled = true;
    ringStop();
    try {
      await api(`/host/offers/${oid}/${ok ? 'accept' : 'decline'}`, { method: 'POST', body: ok ? {} : { reason: reason || 'busy' } });
      try { SEEN_INC[oid] = 1 } catch (_) {}
      toast(ok ? (LAB() ? 'Booking accepted · the family has been told' : 'Accepted · the family has been told') : 'Passed to the next nearest partner');
      if (ok && navigator.vibrate) navigator.vibrate(40);
    } catch (e) { toast(e.message) }
    OFFERS = OFFERS.filter(o => o.id !== oid); DECL = null;
    sheet();
    if (view === 'host') loadPage(); else if (view === 'orders' && VIEWS.orders) VIEWS.orders();
  }

  /* ---------- the ringing sheet (every page except the host page on a wide screen, which shows it inline) ---------- */
  function sheet() {
    let el = document.getElementById('hsheet');
    const inline = view === 'host' && innerWidth > 860;
    const list = OFFERS.filter(o => o.left > 0);
    if (!list.length || inline) { if (el) el.remove(); if (!list.length) ringStop(); else if (RINGON) ringStart(); return }
    const o = list[0], lab = o.kind === 'lab', col = lab ? '#5B8CFF' : '#16A34A';
    const fresh = !el || el.dataset.oid !== o.id;
    if (!el) { el = document.createElement('div'); el.id = 'hsheet'; el.setAttribute('role', 'dialog'); el.setAttribute('aria-modal', 'true'); document.body.appendChild(el) }
    if (fresh) {
      el.dataset.oid = o.id; el.className = lab ? 'lab' : '';
      el.innerHTML = `<div class="wrap"><div class="bel">${IC.bell.replace('width="22" height="22"', 'width="22" height="22" style="color:#fff"')}</div><div class="sh">
        <div class="tp"><div style="min-width:0"><div class="eb">${E(eyebrow(o))}</div><div class="amt">${R0(o.total)}</div><div class="rc">You receive ${R0(o.receive)} after ${o.feePct}%</div>
        ${RINGON ? '' : '<button class="snd" id="hsnd">Turn on sound</button>'}</div>
        <div class="cnt">${ring(o.left, o.window, 44, 9, col)}<b><span class="hleft">${o.left}</span><small>SECONDS</small></b></div></div>
        ${itemsHtml(o, 'it')}
        <div class="meta">${o.km < 50 ? `<span>${IC.pin} ${o.km} km${o.area ? ' · ' + E(o.area) : ''}</span>` : ''}<span>${lab ? (o.freeTech ? E(o.freeTech) + ' is free' : 'No technician free yet') : (o.payment === 'cod' ? 'Cash on delivery' : 'Paid online')}</span></div>
        ${!lab && o.items.some(i => i.rx) ? `<div class="note">${o.erx ? `Digital prescription signed by Dr ${E(o.erx.doctor)}. Your pharmacist confirms it after you accept.` : o.rxShared ? 'Prescription attached. Your pharmacist checks it after you accept.' : 'No prescription attached for the Rx items.'}</div>` : ''}
        ${list.length > 1 ? `<div class="more">${list.length - 1} more waiting after this one</div>` : ''}
        <div class="bt"><button class="no" id="hno">Decline</button><button class="go" id="hok">${IC.ck}Accept</button></div>
        <div class="why" id="hwhy" hidden>${Object.entries(H ? H.reasons : { busy: 'Too busy right now', no_stock: 'Out of stock', closing: 'Closing soon', far: 'Too far', no_tech: 'No technician free' }).filter(([k]) => lab ? k !== 'no_stock' : k !== 'no_tech').map(([k, v]) => `<button data-r="${k}">${E(v)}</button>`).join('')}</div>
        <div class="ft">If you don't answer, the ${lab ? 'booking' : 'order'} goes to the next nearest partner.</div></div></div>`;
      el.querySelector('#hok').onclick = e => answer(o.id, true, e.currentTarget);
      el.querySelector('#hno').onclick = () => { const w = el.querySelector('#hwhy'); w.hidden = !w.hidden };
      el.querySelectorAll('#hwhy [data-r]').forEach(b => b.onclick = () => answer(o.id, false, b, b.dataset.r));
      const sb = el.querySelector('#hsnd'); if (sb) sb.onclick = () => { RINGON = true; try { localStorage.setItem('uh-ring', '1') } catch (_) {} unlockAudio(); beep(); sb.remove(); ringStart() };
      if (navigator.vibrate) navigator.vibrate([300, 120, 300, 120, 300]);
    }
    if (RINGON) ringStart();
  }

  /* one second tick: count down every visible ring without redrawing anything */
  setInterval(() => {
    if (!OFFERS.length) return;
    let gone = false;
    OFFERS.forEach(o => { o.left = Math.max(0, o.left - 1); if (!o.left) gone = true });
    document.querySelectorAll('[data-oid]').forEach(card => {
      const o = OFFERS.find(x => x.id === card.dataset.oid); if (!o) return;
      card.querySelectorAll('.hleft').forEach(b => b.textContent = card.id === 'hsheet' ? o.left : o.left + 's');
      const arc = card.querySelector('circle.arc'); if (arc) { const C = +arc.getAttribute('stroke-dasharray'); arc.setAttribute('stroke-dashoffset', (C * (1 - o.left / o.window)).toFixed(1)) }
    });
    if (gone) { OFFERS = OFFERS.filter(o => o.left > 0); sheet(); if (view === 'host') loadPage() }
  }, 1000);

  /* ---------- heartbeat & poll ---------- */
  async function beat() {
    if (!isHost() || document.hidden) return schedule();
    try {
      const r = await api('/host/beat', { method: 'POST', quiet: true });
      const before = OFFERS.map(o => o.id).join();
      OFFERS = r.offers || [];
      const now = OFFERS.map(o => o.id).join();
      if (H) { H.state = r.state; H.working = r.working }
      if (before !== now) { if (view === 'host') loadPage(); sheet() }
      if (ME && ME.store) ME.store.hostState = r.state;
    } catch (e) {}
    schedule();
  }
  function schedule() {
    clearTimeout(BEAT);
    if (!isHost()) return;
    const st = (H && H.state) || (ME.store && ME.store.hostState);
    if (!['online', 'busy', 'legacy'].includes(st) && !OFFERS.length) { BEAT = setTimeout(beat, 30000); return }
    BEAT = setTimeout(beat, OFFERS.length ? 3000 : 15000);
  }
  let RZ = null, WIDE = innerWidth > 860;
  addEventListener('resize', () => { clearTimeout(RZ); RZ = setTimeout(() => { const w = innerWidth > 860; if (w !== WIDE) { WIDE = w; if (view === 'host') draw() } sheet() }, 150) });
  document.addEventListener('visibilitychange', () => { if (!document.hidden && isHost()) beat() });
  if (navigator.serviceWorker) navigator.serviceWorker.addEventListener('message', e => { if (e.data && e.data.uh === 'ring') beat(); if (e.data && e.data.uh === 'nav' && /#host/.test(e.data.url || '') && isHost()) { view = 'host'; render() } });

  /* the old pharmacy-only poll (three-minute rings, light card) hands over to this one */
  window.pollIncoming = function () { if (isHost()) beat() };
  window.showIncoming = function () {};

  function unlockAudio() { try { ACTX = ACTX || new (window.AudioContext || window.webkitAudioContext)(); ACTX.resume() } catch (_) {} }

  /* ---------- phone notifications ---------- */
  async function pushOn() {
    try {
      const k = await api('/host/push-key');
      if (!k.key) return toast('Phone notifications are not switched on for Urban Health yet. The screen still rings while it is open.');
      const perm = await Notification.requestPermission();
      if (perm !== 'granted') return toast('Allow notifications for Urban Health Partner in your phone settings.');
      const reg = await navigator.serviceWorker.register('/partner/sw.js', { scope: '/partner/' });
      await navigator.serviceWorker.ready;
      const raw = atob(k.key.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - k.key.length % 4) % 4));
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: Uint8Array.from(raw, c => c.charCodeAt(0)) });
      await api('/host/push', { method: 'POST', body: { subscription: sub.toJSON() } });
      localStorage.setItem('uh-host-push', ME.store.id);
      await api('/host/push/test', { method: 'POST' });
      toast('This phone will ring for new orders');
      if (view === 'host') loadPage();
    } catch (e) { toast(e.message || 'Could not turn on notifications') }
  }

  /* ---------- the side bar: a dot on Host mode while online ---------- */
  function decorate() {
    const b = document.querySelector('nav button[data-v=host]');
    if (!b) return;
    const st = (H && H.state) || (ME && ME.store && ME.store.hostState);
    let d = b.querySelector('.hdot');
    if (st === 'online' || st === 'busy' || st === 'paused') { if (!d) { d = document.createElement('i'); d.className = 'hdot'; b.appendChild(d) } d.classList.toggle('p', st !== 'online') }
    else if (d) d.remove();
  }
  const _render = window.render;
  window.render = function () { const r = _render.apply(this, arguments); try { decorate(); sheet() } catch (_) {} return r };
  setTimeout(() => { if (isHost()) beat() }, 1500);
})();
