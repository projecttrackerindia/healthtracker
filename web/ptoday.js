/* Partner day-to-day (Dec 2026): Today, bulk report upload, earnings and payouts, and the phone token counter.
   Loaded after the portal's main script, pdesk.js and phost.js; uses its globals ($, E, api, toast, money, uhAsk,
   uhConfirm, VIEWS, ME, view, render, load, LASTO, LB, ordCard, wireOrd, passOrder, packOrder, handOver, eyeb).

   Layout rules, as elsewhere in the portal: every region is drawn at its final size before data arrives, a refresh
   rewrites only the regions whose data changed (so nothing flickers while the screen is left open all day), numbers
   are tabular, and every button is a 44 px target or bigger. Nothing here sends a report, moves money or calls a
   patient without a person pressing a button that says so. */
(function () {
  'use strict';
  const R0 = n => '₹' + Math.round(Number(n || 0)).toLocaleString('en-IN');
  const R2 = n => { const v = Number(n || 0); return '₹' + v.toLocaleString('en-IN', { minimumFractionDigits: v % 1 ? 2 : 0, maximumFractionDigits: 2 }) };
  const KIND = () => (ME && ME.store && ME.store.kind) || '';
  const MONEY = () => ME && /^(owner|manager)$/.test(ME.user.role);
  const hm = t => t ? new Date(t * 1000).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' }).toUpperCase() : '';
  const short = id => String(id || '').slice(-6).toUpperCase();
  const mmss = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
  const buzz = (ms = 12) => { try { if (navigator.vibrate) navigator.vibrate(ms) } catch (_) {} };
  const patch = (id, html) => { const el = document.getElementById(id); if (!el) return false; if (el.__h === html) return false; el.__h = html; el.innerHTML = html; return true };
  const ymd = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const ist = () => { const d = new Date(Date.now() + (330 + new Date().getTimezoneOffset()) * 60000); return d };   // today's date as India sees it

  /* ---------------------------------------------------------------------------------------------- styles */
  const css = document.createElement('style');
  css.id = 'ptcss';
  css.textContent = `
  .pt,.pt-sheet,.qc{--tg:#116634;--tgb:#E7F6EC;--ta:#8A4B00;--tab:#FFF4E0;--tr:#B42318;--trb:#FDECEA;--tb:#1D5BD8;--tbb:#EEF3FD;}.pt{font-variant-numeric:tabular-nums}
  .pt-hd{display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap;margin-bottom:16px}.pt-hd h1{margin:0}
  .pt-live{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.pt-up{font-size:13px;color:var(--mute);display:inline-flex;align-items:center;gap:6px}
  .pt-up i{width:8px;height:8px;border-radius:50%;background:#22A05A;box-shadow:0 0 0 3px rgba(34,160,90,.18)}.pt-up.off i{background:#B9C0CC;box-shadow:none}
  .pt-chip{display:inline-flex;align-items:center;gap:6px;min-height:34px;padding:0 14px;border-radius:999px;border:0;font:600 13.5px var(--font);cursor:pointer;background:#E6E9EF;color:var(--ink)}
  .pt-chip.g{background:var(--tgb);color:var(--tg)}.pt-chip.a{background:var(--tab);color:var(--ta)}.pt-chip.r{background:var(--trb);color:var(--tr)}
  .pt-k{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-bottom:16px}
  .pt-kc{background:var(--card);border-radius:20px;padding:16px 18px;min-height:104px;box-shadow:0 1px 2px rgba(0,0,0,.04);display:flex;flex-direction:column;gap:2px;border:0;text-align:left;font:inherit;color:inherit;cursor:default}
  button.pt-kc{cursor:pointer}button.pt-kc:hover{box-shadow:0 0 0 2px var(--tbb)}
  .pt-kc small{font-size:13.5px;font-weight:600;color:var(--mute)}.pt-kc b{font-size:32px;letter-spacing:-.03em;line-height:1.15}.pt-kc span{font-size:13px;color:var(--mute)}
  .pt-kc.hot{box-shadow:0 0 0 2px var(--tb)}.pt-kc.hot b{color:var(--tb)}
  .pt-g{display:grid;grid-template-columns:minmax(0,1.65fr) minmax(300px,1fr);gap:16px;align-items:start}
  .pt-col{display:flex;flex-direction:column;gap:16px;min-width:0}
  .pt-card{background:var(--card);border-radius:22px;padding:18px 20px;box-shadow:0 1px 2px rgba(0,0,0,.04);min-width:0}
  .pt-card h2{margin:0;font-size:19px;letter-spacing:-.02em}.pt-ch{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px}
  .pt-tabs{display:flex;background:#EEF0F4;border-radius:999px;padding:3px;gap:2px;max-width:100%;overflow-x:auto;scrollbar-width:none}
  .pt-tabs button{border:0;background:none;min-height:36px;padding:0 14px;border-radius:999px;font:600 14px var(--font);color:var(--mute);white-space:nowrap;cursor:pointer}
  .pt-tabs button[aria-selected=true]{background:var(--card);color:var(--ink);box-shadow:0 1px 3px rgba(0,0,0,.12)}
  .pt-tabs em{font-style:normal;font-size:12.5px;margin-left:5px;padding:1px 7px;border-radius:999px;background:#DDE1E8;color:var(--ink)}.pt-tabs em.r{background:#E5484D;color:#fff}
  .pt-r{display:flex;align-items:center;gap:12px;padding:12px 2px;border-top:1px solid var(--line);min-height:68px}.pt-r:first-child{border-top:0}
  .pt-dot{width:10px;height:10px;border-radius:50%;flex:none;background:#B9C0CC}.pt-dot.n{background:#E3A008}.pt-dot.a{background:#E5484D}.pt-dot.b{background:var(--tb)}.pt-dot.g{background:#22A05A}
  .pt-rx{flex:1;min-width:0}.pt-rx b{display:block;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.pt-rx small{display:block;font-size:13.5px;color:var(--mute);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .pt-rx .pt-st{display:inline-block;font-size:12.5px;font-weight:600;border-radius:999px;padding:1px 8px;margin-right:6px;background:#EEF0F4;color:var(--ink2)}
  .pt-st.n{background:#FFF1D6;color:#7A4A00}.pt-st.a{background:var(--trb);color:var(--tr)}.pt-st.b{background:var(--tbb);color:var(--tb)}.pt-st.g{background:var(--tgb);color:var(--tg)}
  .pt-ra{display:flex;align-items:center;gap:8px;flex:none}.pt-amt{font-size:15px;min-width:58px;text-align:right}
  .pt-b{border:0;border-radius:999px;min-height:44px;padding:0 16px;font:600 14.5px var(--font);cursor:pointer;background:#EEF0F4;color:var(--ink);white-space:nowrap;display:inline-flex;align-items:center;justify-content:center;gap:6px}
  .pt-b.p{background:var(--tb);color:#fff}.pt-b.q{background:none;color:var(--tb);padding:0 10px}.pt-b:disabled,.pt-b[aria-busy=true]{opacity:.5;pointer-events:none}
  .pt-cd{font-size:12.5px;font-weight:700;color:#7A4A00;background:#FFF1D6;border-radius:999px;padding:2px 8px;margin-left:6px}
  .pt-empty{padding:26px 10px;text-align:center;color:var(--mute);font-size:14.5px}
  .pt-ac{display:flex;align-items:center;gap:12px;width:100%;border:0;background:none;text-align:left;padding:11px 4px;border-top:1px solid var(--line);font:inherit;color:inherit;cursor:pointer;min-height:56px;border-radius:12px}
  .pt-ac:first-of-type{border-top:0}.pt-ac:hover{background:#F6F7FA}.pt-ac>i{width:34px;height:34px;border-radius:50%;display:grid;place-items:center;font-style:normal;font-weight:700;font-size:14px;flex:none;background:#EEF0F4;color:var(--ink2)}
  .pt-ac.r>i{background:var(--trb);color:var(--tr)}.pt-ac.a>i{background:var(--tab);color:var(--ta)}.pt-ac b{display:block;font-size:14.5px}.pt-ac small{display:block;font-size:13px;color:var(--mute)}.pt-ac>span{flex:1;min-width:0}
  .pt-ac>em{font-style:normal;color:var(--mute);font-size:18px}
  .pt-mm{display:grid;grid-template-columns:1fr 1fr;gap:12px}.pt-mm>div{background:#F6F7FA;border-radius:16px;padding:12px 14px}
  .pt-mm small{display:block;font-size:13px;font-weight:600;color:var(--mute)}.pt-mm b{display:block;font-size:24px;letter-spacing:-.02em}.pt-mm span{display:block;font-size:12.5px;color:var(--mute);line-height:1.4}
  .pt-sf{display:flex;align-items:center;gap:10px;padding:9px 0;border-top:1px solid var(--line)}.pt-sf:first-of-type{border-top:0}
  .pt-av{width:32px;height:32px;border-radius:50%;background:#E6E9EF;display:grid;place-items:center;font-weight:700;font-size:13px;flex:none}
  .pt-sf b{display:block;font-size:14px}.pt-sf small{display:block;font-size:13px;color:var(--mute)}.pt-sf>div{flex:1;min-width:0}
  .pt-sf .pt-dot{width:8px;height:8px}
  .pt-dr{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px 12px;align-items:center;padding:14px 0;border-top:1px solid var(--line)}.pt-dr:first-of-type{border-top:0}
  .pt-dr .nm b{display:block;font-size:15.5px}.pt-dr .nm small{font-size:13px;color:var(--mute)}
  .pt-dr .now{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}.pt-dr .now big{font-size:34px;font-weight:700;letter-spacing:-.03em;line-height:1;color:var(--tb)}
  .pt-dr .now span{font-size:13.5px;color:var(--mute)}.pt-dr .bt{display:flex;gap:8px;grid-column:2;grid-row:1/3}
  .pt-sk{background:linear-gradient(90deg,var(--card),#EEF0F4,var(--card));background-size:200% 100%;animation:tsk 1.4s infinite;border-radius:22px}
  .pt-foot{font-size:13px;color:var(--mute);margin:8px 0 0;line-height:1.5}
  @media (max-width:1100px){.pt-k{grid-template-columns:repeat(2,minmax(0,1fr))}}
  @media (max-width:900px){.pt-g{display:flex;flex-direction:column}.pt-col{display:contents}#pt-q{order:1}#pt-a{order:2}#pt-o{order:3}#pt-m{order:4}#pt-s{order:5}.pt-g>.pt-col>*{width:100%}}
  @media (max-width:560px){.pt-k{gap:10px}.pt-kc{padding:12px 14px;min-height:92px}.pt-kc b{font-size:26px}.pt-card{padding:16px 14px;border-radius:20px}
    .pt-r{flex-wrap:wrap;gap:8px 10px}.pt-rx{flex:1 1 calc(100% - 24px)}.pt-ra{width:100%;padding-left:22px}.pt-ra .pt-amt{margin-right:auto;text-align:left;min-width:74px}.pt-tabs .xs{display:none}.pt-ra .pt-b{flex:1}
    .pt-dr{grid-template-columns:minmax(0,1fr)}.pt-dr .bt{grid-column:1;grid-row:auto}.pt-dr .bt .pt-b{flex:1}.pt-mm b{font-size:20px}}
  @media (prefers-reduced-motion:reduce){.pt-sk{animation:none}}

  /* bulk reports */
  .br-drop{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;text-align:center;border:2px dashed #C9D6F5;background:#F6F9FF;border-radius:22px;padding:28px 18px;color:var(--tb);cursor:pointer;min-height:150px;transition:background .15s,border-color .15s}
  .br-drop.on{background:#E8EFFD;border-color:var(--tb)}.br-drop b{font-size:17px;color:var(--ink)}.br-drop small{color:var(--mute);font-size:13.5px;max-width:520px}
  .br-t{width:100%;border-collapse:separate;border-spacing:0;font-size:14px}.br-t th{text-align:left;font-size:12.5px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--mute);padding:8px 10px;border-bottom:1px solid var(--line)}
  .br-t td{padding:12px 10px;border-bottom:1px solid var(--line);vertical-align:middle}.br-t tr:last-child td{border-bottom:0}
  .br-t td.f b{display:block;max-width:240px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.br-t td.f small,.br-why{display:block;color:var(--mute);font-size:12.5px}
  .br-t select{min-height:44px;border-radius:12px;width:100%;max-width:340px;background:var(--card)}
  .br-p{display:inline-flex;align-items:center;gap:5px;font-size:12.5px;font-weight:700;border-radius:999px;padding:3px 10px;white-space:nowrap}
  .br-p.high{background:var(--tgb);color:var(--tg)}.br-p.medium{background:var(--tab);color:var(--ta)}.br-p.low{background:var(--trb);color:var(--tr)}.br-p.staff{background:var(--tbb);color:var(--tb)}.br-p.n{background:#EEF0F4;color:var(--ink2)}
  .br-ck{display:inline-flex;align-items:center;gap:8px;min-height:44px;cursor:pointer;font-size:14px;font-weight:600;white-space:nowrap}.br-ck input{width:22px;height:22px;accent-color:var(--tb);margin:0}
  .br-ck.dis{opacity:.45;cursor:not-allowed}
  .br-x{width:40px;height:40px;border-radius:50%;border:0;background:none;color:var(--mute);font-size:22px;cursor:pointer}.br-x:hover{background:#F1F3F7}
  .br-bar{position:sticky;bottom:12px;z-index:30;margin-top:14px;background:var(--ink);color:#fff;border-radius:20px;padding:12px 14px 12px 18px;display:flex;align-items:center;gap:12px;flex-wrap:wrap;box-shadow:0 18px 40px -16px rgba(0,0,0,.5)}
  .br-bar span{flex:1;min-width:180px;font-size:14px}.br-bar b{font-size:15px}.br-bar .pt-b{background:#fff;color:var(--ink)}.br-bar .pt-b.p{background:var(--tb);color:#fff}
  .br-warn{color:var(--tr);font-size:12.5px;font-weight:600;display:block;margin-top:3px}
  .br-done{color:var(--tg);font-weight:700}
  @media (max-width:760px){.br-t thead{display:none}.br-t,.br-t tbody{display:block}.br-t tr{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px 10px;padding:12px 0;border-bottom:1px solid var(--line)}
    .br-t td{border:0;padding:0}.br-t td.f{grid-column:1}.br-t td.x{grid-column:2;grid-row:1}.br-t td.m,.br-t td.c,.br-t td.k{grid-column:1/-1}.br-t select{max-width:none}.br-t td.f b{max-width:none}
    .br-bar{bottom:84px}}

  /* earnings */
  .er-seg{display:inline-flex;background:#E6E9EF;border-radius:999px;padding:3px;gap:2px;max-width:100%;overflow-x:auto;scrollbar-width:none}
  .er-seg button{border:0;background:none;min-height:36px;padding:0 14px;border-radius:999px;font:600 14px var(--font);color:var(--mute);white-space:nowrap;cursor:pointer}.er-seg button.on{background:var(--card);color:var(--ink);box-shadow:0 1px 3px rgba(0,0,0,.12)}
  .er-bars{display:flex;align-items:flex-end;gap:8px;height:150px;margin:14px 0 4px}.er-bars>button{flex:1;min-width:0;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;gap:6px;height:100%;border:0;background:none;padding:0;font:inherit;color:inherit;cursor:pointer}
  .er-bars i{display:block;width:100%;max-width:46px;border-radius:8px 8px 4px 4px;background:#C9D6F5;min-height:3px}.er-bars>button.on i{background:var(--tb)}.er-bars small{font-size:12px;color:var(--mute)}.er-bars em{font-style:normal;font-size:11.5px;color:var(--ink2);white-space:nowrap}
  .er-t{width:100%;border-collapse:collapse;font-size:14px}.er-t th{text-align:left;font-size:12.5px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--mute);padding:8px 8px;border-bottom:1px solid var(--line)}
  .er-t td{padding:11px 8px;border-bottom:1px solid var(--line)}.er-t td.n,.er-t th.n{text-align:right;white-space:nowrap}.er-t tr:last-child td{border-bottom:0}.er-t small{display:block;color:var(--mute);font-size:12.5px}
  .er-flow{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}.er-flow>div{background:#F6F7FA;border-radius:16px;padding:12px 14px}.er-flow small{display:block;font-size:13px;font-weight:600;color:var(--mute)}.er-flow b{font-size:22px;letter-spacing:-.02em}.er-flow span{display:block;font-size:12.5px;color:var(--mute)}
  .er-pm{display:flex;align-items:center;gap:12px;padding:12px 0;border-top:1px solid var(--line);flex-wrap:wrap}.er-pm:first-of-type{border-top:0}.er-pm>div{flex:1;min-width:160px}.er-pm b{display:block}.er-pm small{color:var(--mute);font-size:13px}
  @media (max-width:760px){.er-flow{grid-template-columns:1fr}.er-t thead{display:none}.er-t,.er-t tbody{display:block}.er-t tr{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:2px 10px;padding:10px 0;border-bottom:1px solid var(--line)}
    .er-t td{border:0;padding:0}.er-t td.n{text-align:right}.er-t td.hide{display:none}.er-bars em{display:none}
    .er-t td.cm{text-align:left;color:var(--mute);font-size:13px}.er-t td.cm small{display:inline;margin-left:4px}}
  @media (max-width:900px){.er-o1{order:1}.er-o2{order:2}.er-o3{order:3}.er-o4{order:4}.er-o5{order:5}}

  /* the phone token counter */
  body.qc-on .app>aside,body.qc-on .ptop,body.qc-on .pask,body.qc-on .dkai{display:none!important}
  body.qc-on main{padding:0!important;max-width:none!important}body.qc-on .app{grid-template-columns:1fr!important}
  .qc{max-width:520px;margin:0 auto;min-height:100dvh;display:flex;flex-direction:column;background:var(--bg);padding:max(10px,env(safe-area-inset-top)) 12px calc(12px + env(safe-area-inset-bottom));font-variant-numeric:tabular-nums;user-select:none;-webkit-user-select:none}
  .qc-top{display:flex;align-items:center;gap:8px}.qc-back{width:44px;height:44px;border-radius:50%;border:0;background:var(--card);font-size:22px;cursor:pointer;flex:none;color:var(--ink)}
  .qc-doc{flex:1;min-width:0;min-height:48px;border:0;border-radius:16px;background:var(--card);text-align:left;padding:4px 14px;font:inherit;color:inherit;cursor:pointer;display:flex;align-items:center;gap:8px}
  .qc-doc span{flex:1;min-width:0}.qc-doc b{display:block;font-size:16px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.qc-doc small{display:block;font-size:12.5px;color:var(--mute);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.qc-next>span{flex:none}
  .qc-w{flex:none;min-width:72px;padding:0 6px;height:48px;border-radius:16px;background:#0B1220;color:#fff;display:flex;flex-direction:column;align-items:center;justify-content:center;line-height:1.1}.qc-w b{font-size:20px}.qc-w small{font-size:11px;opacity:.75}
  .qc-now{margin-top:12px;background:#1D5BD8;color:#fff;border-radius:28px;padding:18px 18px 16px;text-align:center;position:relative;flex:1;display:flex;flex-direction:column;justify-content:center;min-height:200px}
  .qc-now small{font-size:14px;font-weight:600;opacity:.85}.qc-now big{display:block;font-size:min(30vw,120px);font-weight:800;letter-spacing:-.05em;line-height:1}.qc-now strong{display:block;font-size:20px;margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .qc-now span{display:block;font-size:14px;opacity:.85;margin-top:2px}.qc-now.idle{background:#24324B}.qc-late{font-style:normal;position:absolute;top:12px;right:12px;background:#FFF4E0;color:#8A4B00;font-size:12.5px;font-weight:700;border-radius:999px;padding:3px 10px}
  .qc-next{display:flex;gap:6px;align-items:center;overflow-x:auto;scrollbar-width:none;padding:10px 2px 2px;font-size:13.5px;color:var(--mute)}.qc-next i{font-style:normal;flex:none;background:var(--card);color:var(--ink);border-radius:999px;padding:5px 11px;font-weight:600}
  .qc-pad{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:12px}
  .qc-btn{border:0;border-radius:22px;min-height:68px;font:700 17px var(--font);cursor:pointer;background:var(--card);color:var(--ink);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;box-shadow:0 1px 2px rgba(0,0,0,.05);transition:transform .08s,background .15s;touch-action:manipulation}
  .qc-btn small{font-size:12.5px;font-weight:600;color:var(--mute)}.qc-btn:active{transform:scale(.97)}
  .qc-btn:disabled{opacity:.38;pointer-events:none}.qc-btn[aria-busy=true]{opacity:.6;pointer-events:none}
  .qc-btn.call{grid-column:1/-1;min-height:84px;background:#0B1220;color:#fff;font-size:21px}.qc-btn.call small{color:rgba(255,255,255,.75)}
  .qc-btn.in{background:#E7F6EC;color:#116634}.qc-btn.done{background:#EEF3FD;color:#1D5BD8}.qc-btn.skip{background:#FDECEA;color:#B42318}.qc-btn.late{background:#FFF4E0;color:#8A4B00}
  .qc-btn.walk{background:var(--card)}
  .qc-sheet{position:fixed;inset:0;z-index:400;background:rgba(10,14,24,.4);display:flex;align-items:flex-end;justify-content:center;animation:uhdf .15s ease}
  .qc-sh{width:100%;max-width:520px;max-height:88dvh;overflow:auto;background:var(--card);border-radius:26px 26px 0 0;padding:18px 16px calc(16px + env(safe-area-inset-bottom));animation:uhdu .22s cubic-bezier(.2,.8,.2,1)}
  .qc-sh h3{margin:0 0 12px;font-size:20px}.qc-sh label{display:block;font-size:13.5px;font-weight:600;color:var(--mute);margin:10px 0 6px}
  .qc-sh input[type=text],.qc-sh input[type=tel]{min-height:52px;font-size:17px;border-radius:14px}
  .qc-opt{display:flex;align-items:center;gap:12px;width:100%;min-height:60px;border:0;border-radius:16px;background:#F6F7FA;margin-bottom:8px;padding:8px 14px;font:inherit;color:inherit;text-align:left;cursor:pointer}
  .qc-opt.on{box-shadow:inset 0 0 0 2px #1D5BD8;background:#EEF3FD}.qc-opt span{flex:1;min-width:0}.qc-opt b{display:block;font-size:16px}.qc-opt small{display:block;font-size:13px;color:var(--mute)}
  .qc-opt em{font-style:normal;font-weight:700;min-width:30px;text-align:center;border-radius:999px;background:#E6E9EF;padding:3px 8px}
  .qc-wa{display:flex!important;gap:12px;align-items:flex-start;color:var(--ink)!important;font-size:15px!important;font-weight:500!important;background:#F6F7FA;border-radius:14px;padding:12px;cursor:pointer}
  .qc-wa input{width:24px;height:24px;flex:none;margin:0;accent-color:#1D5BD8}.qc-sh .qc-btn:not(.call):not(.late){background:#F1F3F7}.qc-wa small{display:block;color:var(--mute);font-size:12.5px;margin-top:2px}
  .qc-row{display:flex;gap:10px;margin-top:14px}.qc-row .qc-btn{flex:1;min-height:56px;font-size:16px}
  .qc-lt{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.qc-lt .qc-btn{min-height:60px}
  @media (min-width:700px){.qc{min-height:calc(100dvh - 20px);padding-top:18px}}
  `;
  document.head.appendChild(css);

  /* --------------------------------------------------------------------------------------- shared: a side sheet */
  function sheet(html, cls) {
    uhDlgCss();
    const d = document.createElement('div');
    d.className = 'uhdlg pt-sheet';
    d.innerHTML = `<div class="uhdc ${cls || ''}" role="dialog" aria-modal="true" style="max-width:${cls === 'wide' ? 640 : 460}px;max-height:88vh;overflow:auto;position:relative">${html}</div>`;
    d.onclick = e => { if (e.target === d) d.remove() };
    const kd = e => { if (e.key === 'Escape') { d.remove(); document.removeEventListener('keydown', kd) } };
    document.addEventListener('keydown', kd);
    document.body.appendChild(d);
    return d;
  }
  async function fullOrder(id) {
    let o = (typeof LASTO !== 'undefined' && LASTO || []).find(x => x.id === id);
    if (o) return o;
    const r = await api('/orders?status=open');
    LASTO = r.orders || [];
    return LASTO.find(x => x.id === id) || null;
  }
  async function openOrder(id) {
    let o;
    try { o = await fullOrder(id) } catch (e) { toast(e.message); return }
    if (!o) { toast('That order has moved on'); TD.refresh(); return }
    const d = sheet(`<button class="br-x" style="position:absolute;right:10px;top:10px" aria-label="Close" data-x>×</button><div class="lbpo" style="margin-top:22px">${ordCard(o)}</div>`, 'wide');
    d.querySelector('[data-x]').onclick = () => d.remove();
    wireOrd(d);
  }

  /* ============================================================================================== TODAY */
  const TD = { d: null, sid: '', tab: 'act', timer: 0, tick: 0, busy: new Set(), at: 0, err: '' };
  window.loadToday = () => TD.refresh();          // older helpers (hand over, pack) call this after they finish
  const noun = () => KIND() === 'lab' ? 'booking' : 'order';

  VIEWS.today = () => {
    if (KIND() === 'bloodbank') return VIEWS.bbtoday();
    document.querySelectorAll('.pt-sheet').forEach(x => x.remove());   // an action finished in a sheet re-renders the page
    const m = $('#main'), sid = ME.store.id;
    if (TD.sid !== sid) { TD.d = null; TD.sid = sid; TD.tab = 'act' }
    const hosp = KIND() === 'hospital', staffOnly = /^(tech|delivery)$/.test(ME.user.role);
    m.innerHTML = `<div class="pt" id="pt"><div class="pt-hd"><div><div class="peb">${E(eyeb())}</div><h1>Today</h1></div><div class="pt-live" id="pt-live"></div></div>
      <div class="pt-k" id="pt-k">${[0, 1, 2, 3].map(() => '<div class="pt-kc pt-sk"></div>').join('')}</div>
      <div class="pt-g"><div class="pt-col">${hosp ? '<section class="pt-card" id="pt-q"><div class="pt-sk" style="height:180px"></div></section>' : ''}<section class="pt-card" id="pt-o"><div class="pt-sk" style="height:320px"></div></section></div>
      <div class="pt-col">${staffOnly ? '' : '<section class="pt-card" id="pt-a"><div class="pt-sk" style="height:160px"></div></section>'}${MONEY() ? '<section class="pt-card" id="pt-m"><div class="pt-sk" style="height:150px"></div></section>' : ''}${staffOnly ? '' : '<section class="pt-card" id="pt-s"><div class="pt-sk" style="height:120px"></div></section>'}</div></div></div>`;
    $('#pt').addEventListener('click', onTodayClick);
    if (TD.d) paint();
    TD.refresh();
  };

  TD.refresh = async function () {
    clearTimeout(TD.timer);
    if (view !== 'today' || !$('#pt')) return;
    try { TD.d = await api('/today', { quiet: true }); TD.at = Date.now(); TD.err = '' } catch (e) { TD.err = e.message || 'Offline' }
    if (view !== 'today' || !$('#pt')) return;
    if (TD.d) paint();
    paintLive();
    const fresh = TD.d && TD.d.orders.counts.new;
    TD.timer = setTimeout(TD.refresh, document.hidden ? 30000 : fresh ? 5000 : 15000);
  };
  window.ptRefresh = TD.refresh;
  document.addEventListener('visibilitychange', () => { if (!document.hidden && view === 'today' && $('#pt') && Date.now() - TD.at > 8000) TD.refresh() });

  function paintLive() {
    const d = TD.d, hs = d && d.store.hostState;
    const host = hs && hs !== 'legacy' && !/^(tech|delivery)$/.test(ME.user.role)
      ? `<button class="pt-chip ${hs === 'online' ? 'g' : hs === 'busy' || hs === 'paused' ? 'a' : ''}" data-a="go" data-v="host">${{ online: 'Online · taking ' + noun() + 's', busy: 'Busy · new ' + noun() + 's wait', paused: 'Paused', closed: 'Closed now', offline: 'Offline · go online' }[hs] || 'Host mode'}</button>` : '';
    const up = TD.err ? `<span class="pt-up off"><i></i>${E(TD.err)} · retrying</span>` : TD.at ? `<span class="pt-up"><i></i>Updated ${E(new Date(TD.at).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' }).toUpperCase())}</span>` : '';
    patch('pt-live', host + up);
  }

  function paint() {
    const d = TD.d, o = d.orders, c = o.counts, hosp = KIND() === 'hospital', tk = d.tokens;
    // the four numbers
    let k;
    if (hosp && tk) {
      k = [['Waiting', tk.waiting, tk.total ? `${tk.total} tokens today` : 'No tokens yet', tk.waiting > 0],
        ['With the doctor', tk.inRoom, `${tk.doctors.filter(x => x.now).length} of ${tk.doctors.length} rooms busy`],
        ['Seen today', tk.done, tk.skipped ? `${tk.skipped} passed over` : 'Nobody passed over'],
        ['Average wait', tk.avgWait == null ? '—' : tk.avgWait + ' min', 'From token to called']];
    } else {
      const need = c.new + c.act, today = d.money ? d.money.today : null;
      k = [[c.new ? 'New · needs you' : 'Needs you', need, c.new ? `${c.new} new to ${KIND() === 'lab' ? 'confirm' : 'accept'}` : need ? 'Waiting on your counter' : 'All clear', need > 0, 'act'],
        ['In progress', c.going, KIND() === 'lab' ? 'Visits and samples moving' : 'Packed, with a rider or on the way', false, 'going'],
        ['Done today', c.done, `${c.todayPlaced} placed today`, false, 'done'],
        today ? ['Earned today', R0(today.gross), today.gross ? `${R2(today.net)} yours after ${d.money.feePct}%` : 'Completed orders count here'] : ['Unread messages', (d.actions.find(a => a.key === 'msgs') || {}).n || 0, 'From families']];
    }
    patch('pt-k', k.map(x => `<${x[4] ? 'button' : 'div'} class="pt-kc${x[3] ? ' hot' : ''}" ${x[4] ? `data-a="tab" data-t="${x[4]}"` : ''}><small>${E(x[0])}</small><b>${E(String(x[1]))}</b><span>${E(x[2])}</span></${x[4] ? 'button' : 'div'}>`).join(''));
    if (hosp) patch('pt-q', queueCard(d));
    patch('pt-o', ordersCard(d)); { const po = $('#pt-o'); if (po) po.hidden = !po.innerHTML }
    if ($('#pt-a')) patch('pt-a', actionsCard(d));
    if ($('#pt-m')) patch('pt-m', moneyCard(d));
    if ($('#pt-s')) patch('pt-s', staffCard(d));
    startTick();
  }

  function ordersCard(d) {
    const o = d.orders, lab = KIND() === 'lab', hosp = KIND() === 'hospital';
    const lists = { act: [...o.new, ...o.act], going: o.going, done: o.done };
    if (hosp && !lists.act.length && !lists.going.length && !lists.done.length) {
      return '';                    // a clinic without app orders: the queue is the page
    }
    const tab = TD.tab in lists ? TD.tab : 'act', L = lists[tab];
    const tb = (k, t, n, red) => `<button role="tab" aria-selected="${tab === k}" data-a="tab" data-t="${k}">${t}<em class="${red && n ? 'r' : ''}">${n}</em></button>`;
    return `<div class="pt-ch"><h2>${lab ? 'Bookings' : 'Orders'}</h2><div class="pt-tabs" role="tablist">${tb('act', 'Needs you', lists.act.length, true)}${tb('going', 'In progress', lists.going.length)}${tb('done', 'Done<span class="xs"> today</span>', lists.done.length)}</div></div>
      <div>${L.length ? L.map(row).join('') : `<div class="pt-empty">${{ act: `Nothing waiting on you. New ${noun()}s ring here${KIND() === 'pharmacy' || lab ? ' and in Host mode' : ''}.`, going: `Nothing on the way right now.`, done: `Nothing finished yet today.` }[tab]}</div>`}</div>
`;
  }

  function row(m) {
    const lab = m.kind === 'lab';
    let tone = 'g', st = m.label, A = '';
    const b = (a, t, p, extra = '') => `<button class="pt-b${p ? ' p' : ''}" data-a="${a}" data-id="${E(m.id)}" ${extra}>${t}</button>`;
    if (m.bucket === 'done') { tone = ''; st = `${m.label} · ${hm(m.at)}` }
    else if (m.status === 'placed') {
      tone = 'n'; st = 'New';
      A = (lab ? '' : b('pass', 'Can’t take')) + b('acc', lab ? 'Confirm' : 'Accept', 1);
    } else if (m.status === 'return_requested') { tone = 'a'; st = 'Return asked'; A = b('open', 'Open', 1) }
    else if (m.needsVerify) { tone = 'a'; st = 'Prescription to check'; A = b('open', 'Check Rx', 1) }
    else if (lab && /^(collected|processing)$/.test(m.status)) { tone = 'b'; st = m.status === 'collected' ? 'Sample in · report due' : 'Testing · report due'; A = b('rep', 'Upload report', 1) }
    else if (lab && m.status === 'confirmed' && !m.agent) { tone = 'n'; st = m.slot ? 'No technician yet' : 'Confirmed'; A = b('open', m.slot ? 'Assign' : 'Open', !!m.slot) }
    else if (!lab && m.status === 'checking') { tone = 'b'; st = 'To pack'; A = b('pack', 'Pack', 1) }
    else if (!lab && m.status === 'packing') {
      tone = 'b'; st = m.courier === 'uh' ? 'Packed · rider coming' : 'Packed';
      A = m.courier === 'uh' && m.handover ? b('hand', 'Hand over', 1) : m.next.some(n => n.to === 'out') ? b('st', 'Out for delivery', 1, 'data-to="out"') : b('open', 'Open');
    } else if (!lab && m.status === 'out') { tone = 'b'; st = 'Out for delivery'; A = b('st', 'Delivered', 0, 'data-to="delivered"') }
    else { tone = 'b'; A = b('open', 'Open') }
    const sub = [m.items.slice(0, 3).join(', ') + (m.n > 3 ? ` +${m.n - 3}` : ''), m.slot, m.agent ? m.agent : '', m.bucket !== 'done' && m.created ? 'placed ' + hm(m.created) : ''].filter(Boolean).join(' · ');
    const cd = m.status === 'placed' && m.offerLeft > 0 ? `<span class="pt-cd" data-end="${Date.now() + m.offerLeft * 1000}">${mmss(m.offerLeft)}</span>` : '';
    return `<div class="pt-r"><span class="pt-dot ${tone}"></span><div class="pt-rx"><b>${E(m.who)} · #${E(short(m.id))}${cd}</b><small><span class="pt-st ${tone}">${E(st)}</span>${E(sub)}</small></div><div class="pt-ra"><b class="pt-amt">${R0(m.total)}</b>${A}</div></div>`;
  }

  function queueCard(d) {
    const t = d.tokens;
    if (!t) return '';
    const docs = t.doctors;
    return `<div class="pt-ch"><h2>Clinic queue</h2><div style="display:flex;gap:8px;flex-wrap:wrap"><button class="pt-b" data-a="qc">Token counter</button><button class="pt-b q" data-a="desk">Full desk ›</button></div></div>
      ${docs.length ? docs.map(x => `<div class="pt-dr"><div class="nm"><b>${E(x.name)}</b><small>${E(x.specialty || 'Doctor')}${x.paceMin ? ` · about ${x.paceMin} min each` : ''}${x.late ? ` · <span style="color:#8A4B00;font-weight:600">${x.late.min} min late</span>` : ''}</small></div>
        <div class="now"><big>${x.now ? x.now.number : '—'}</big><span>${x.now ? `${x.now.state === 'in' ? 'With the doctor' : 'Called'} · ${E(x.now.who || '')}` : 'Nobody in the room'}</span><span>${x.waiting} waiting${x.next ? ` · next ${x.next}` : ''} · ${x.seen} seen</span></div>
        <div class="bt"><button class="pt-b${x.waiting ? ' p' : ''}" data-a="qnext" data-doc="${E(x.id)}" ${x.waiting || x.now ? '' : 'disabled'}>${x.waiting ? `Call ${x.next}` : x.now ? 'Finish' : 'Call next'}</button><button class="pt-b" data-a="qc" data-doc="${E(x.id)}" aria-label="Open the counter for ${E(x.name)}">Counter</button></div></div>`).join('')
        : '<div class="pt-empty">No doctors on this clinic yet. Urban Health adds doctors and checks their registration — partner@urbanhealth.in.</div>'}`;
  }

  function actionsCard(d) {
    const A = d.actions || [];
    return `<div class="pt-ch"><h2>Pending</h2>${A.length ? `<span class="pt-chip ${A.some(a => a.tone === 'r') ? 'r' : 'a'}" style="cursor:default">${A.reduce((s, a) => s + (a.key === 'prices' ? 0 : a.n), 0) || A.length} to do</span>` : ''}</div>
      ${A.length ? A.map(a => `<button class="pt-ac ${a.tone}" data-a="${a.key === 'low' ? 'low' : 'go'}" data-v="${E(a.go)}" data-k="${E(a.key)}"><i>${a.key === 'prices' || a.key === 'licence' ? '!' : a.n > 99 ? '99+' : a.n}</i><span><b>${E(a.title)}</b><small>${E(a.sub)}</small></span><em aria-hidden="true">›</em></button>`).join('')
        : '<div class="pt-empty" style="padding:18px 6px">Nothing pending. Prescriptions, reports, bookings, refunds, stock and papers that need you show up here.</div>'}`;
  }

  function moneyCard(d) {
    const m = d.money;
    if (!m) return '';
    const op = m.op;
    const tile = (t, x) => `<div><small>${t}</small><b>${R0(x.gross)}</b><span>${x.orders} completed · ${R2(x.fee)} commission<br><b style="display:inline;font-size:13px;color:var(--ink)">${R2(x.net)}</b> yours${x.refunds ? ` · ${R0(x.refunds)} refunded` : ''}</span></div>`;
    return `<div class="pt-ch"><h2>Money</h2><button class="pt-b q" data-a="go" data-v="earnings">Earnings ›</button></div>
      ${op && !m.week.gross && !m.week.refunds ? '' : `<div class="pt-mm">${tile('Today', m.today)}${tile('This week', m.week)}</div>`}
      ${op && op.today ? `<div class="pt-mm" style="margin-top:10px"><div><small>OP fees at the desk · today</small><b>${R0(op.today.desk.amount)}</b><span>${op.today.desk.n} paid · no commission</span></div><div><small>Paid ahead in the app · today</small><b>${R0(op.today.online.amount)}</b><span>${op.today.online.n} visit${op.today.online.n === 1 ? '' : 's'} · payout pending</span></div></div><div class="pt-mm" style="margin-top:10px"><div><small>OP fees at the desk · this week</small><b>${R0(op.week.desk.amount)}</b><span>${op.week.desk.n} paid</span></div><div><small>Paid ahead in the app · this week</small><b>${R0(op.week.online.amount)}</b><span>${op.week.online.n} visit${op.week.online.n === 1 ? '' : 's'} · payout pending</span></div></div>` : ''}
      <p class="pt-foot">Commission ${m.feePct}% on orders the app brings. Counted on the day an order was placed, as in your monthly statement.</p>`;
  }

  function staffCard(d) {
    const S = d.staff || [];
    return `<div class="pt-ch"><h2>On duty</h2>${ME.user.role === 'owner' && KIND() !== 'hospital' ? '<button class="pt-b q" data-a="go" data-v="team">Team ›</button>' : ''}</div>
      ${S.length ? S.map(x => `<div class="pt-sf"><span class="pt-av">${E((x.name || '?').replace(/^Dr\.?\s*/i, '').split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase())}</span><div><b>${E(x.name)}</b><small>${E(x.role)} · ${E(x.state)}</small></div><span class="pt-dot ${x.tone}"></span></div>`).join('')
        : '<div class="pt-empty" style="padding:16px 6px">Nobody has signed in yet today.</div>'}`;
  }

  function startTick() {
    clearInterval(TD.tick);
    if (!document.querySelector('#pt .pt-cd')) return;
    TD.tick = setInterval(() => {
      const els = document.querySelectorAll('#pt .pt-cd[data-end]');
      if (!els.length) return clearInterval(TD.tick);
      els.forEach(x => { const l = Math.max(0, (+x.dataset.end - Date.now()) / 1000); x.textContent = l > 0 ? mmss(l) : 'time up' });
    }, 1000);
  }

  async function onTodayClick(e) {
    const b = e.target.closest('[data-a]');
    if (!b || !$('#pt') || !$('#pt').contains(b)) return;
    const a = b.dataset.a, id = b.dataset.id;
    if (a === 'tab') { TD.tab = b.dataset.t; paint(); if (b.classList.contains('pt-kc')) { const o = $('#pt-o'); if (o) o.scrollIntoView({ behavior: 'smooth', block: 'start' }) } return }
    if (a === 'go') {
      const v = b.dataset.v;
      if (v === 'today') { TD.tab = 'act'; paint(); $('#pt-o').scrollIntoView({ behavior: 'smooth' }); return }
      if (b.dataset.k === 'reports') BR.pre = '';
      go(v); return;
    }
    if (a === 'desk') { location.href = '/desk'; return }
    if (a === 'qc') { QC.doc = b.dataset.doc || QC.doc; go('qc'); return }
    if (a === 'rep') { BR.pre = id; go('bulk'); return }
    if (a === 'open') { openOrder(id); return }
    if (a === 'low') {
      let pr; try { pr = await api('/prices') } catch (x) { toast(x.message); return }
      const low = (pr.items || []).filter(i => i.price != null && i.stock <= 10).sort((x, y) => x.stock - y.stock).slice(0, 30).map(i => Object.assign({}, i, { perDay: 0 }));
      if (!low.length) { toast('Nothing is running low now'); TD.refresh(); return }
      orderAll(low); return;
    }
    const key = a + ':' + (id || b.dataset.doc || '');
    if (TD.busy.has(key)) return;
    TD.busy.add(key); b.setAttribute('aria-busy', 'true'); buzz();
    try {
      if (a === 'acc') {
        await api(`/orders/${id}/status`, { method: 'POST', body: { status: KIND() === 'lab' || (TD.d.orders.new.find(x => x.id === id) || {}).kind === 'lab' ? 'confirmed' : 'checking', note: '', code: '', sample: '' } });
        toast('Accepted · the family has been told');
      } else if (a === 'pass') { await passOrder(id) }
      else if (a === 'pack') { const o = await fullOrder(id); if (o) packOrder(o) }
      else if (a === 'hand') { await handOver({ id }) }
      else if (a === 'st') {
        const to = b.dataset.to; let code = '';
        if (to === 'delivered') { const v = await uhAsk('4-digit doorstep code from the family (shown in their app):', ''); if (v === null) return; code = v.trim() }
        await api(`/orders/${id}/status`, { method: 'POST', body: { status: to, note: '', code, sample: '' } });
        toast('Updated · the family has been told');
      } else if (a === 'qnext') {
        const r = await api('/queue/next?doctor=' + encodeURIComponent(b.dataset.doc), { method: 'POST' });
        toast(r.called ? `Token ${r.called.number} · ${r.called.member || ''} called` : 'Finished · nobody else is waiting');
      }
    } catch (x) { toast(x.message) }
    finally { TD.busy.delete(key); b.removeAttribute('aria-busy'); TD.refresh() }
  }

  function go(v) {
    if (!VIEWS[v]) { toast('That page is not available for this account'); return }
    view = v; render();
  }

  /* ============================================================================================= BULK REPORTS */
  const BR = { rows: [], open: null, pre: '', seq: 0, sending: false };
  const REPORT_OPEN = ['confirmed', 'assigned', 'en_route', 'arrived', 'collected', 'processing'];
  const LVL = { high: 'Sure match', medium: 'Check this', low: 'Not sure', staff: 'Chosen by you' };

  VIEWS.bulk = async () => {
    const m = $('#main');
    m.innerHTML = head('Upload reports', 'Drop many reports at once. Each is matched to its booking; nothing reaches a family until you check it and press Check and send.', `<button class="pt-b" id="brlist">Bookings board</button>`, `${KIND() === 'lab' ? 'Lab' : 'Hospital lab'} · reports`) +
      `<div class="pt"><label class="br-drop" id="brd"><input type="file" id="brf" accept="application/pdf,image/jpeg,image/png" multiple hidden>
        <svg viewBox="0 0 24 24" width="34" height="34" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 3H7a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1V7z"/><path d="M14 3v4h4M12 17v-6M9 14l3-3 3 3"/></svg>
        <b>Drop report PDFs or photos here, or tap to choose</b><small>Up to 50 at a time, 15 MB each. Name files with the sample ID or order number (e.g. BC778812.pdf) for the surest match. Each file is read on Urban Health's server to find the name, phone, date of birth or sample ID printed on it; nothing is stored until you send.</small></label>
        <div id="brw" style="margin-top:16px"></div></div>`;
    $('#brlist').onclick = () => { LB.list = false; go('orders') };
    const inp = $('#brf'), dz = $('#brd');
    inp.onchange = () => { add([...inp.files]); inp.value = '' };
    ['dragenter', 'dragover'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add('on') }));
    ['dragleave', 'drop'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove('on') }));
    dz.addEventListener('drop', e => add([...(e.dataTransfer && e.dataTransfer.files || [])]));
    $('#brw').addEventListener('change', onBulkChange);
    $('#brw').addEventListener('click', onBulkClick);
    await loadOpen();
    paintBulk();
  };

  async function loadOpen() {
    try { const r = await api('/orders?status=open'); BR.open = (r.orders || []).filter(o => o.kind === 'lab' && REPORT_OPEN.includes(o.status)); LASTO = r.orders || [] }
    catch (e) { BR.open = BR.open || []; toast(e.message) }
  }
  const oname = o => (o.member || (o.family && o.family.name) || 'Family');
  const olabel = o => `${oname(o)} · ${(o.items || []).map(i => i.name).slice(0, 2).join(', ')}${(o.items || []).length > 2 ? ' +' + ((o.items || []).length - 2) : ''} · #${short(o.id)}${o.sampleId ? ' · ' + o.sampleId : ''}`;

  function add(files) {
    const ok = files.filter(f => /^(application\/pdf|image\/(jpeg|png))$/.test(f.type) || /\.(pdf|jpe?g|png)$/i.test(f.name));
    if (ok.length < files.length) toast(`${files.length - ok.length} file${files.length - ok.length === 1 ? '' : 's'} skipped: PDF, JPG or PNG only`);
    const room = 50 - BR.rows.filter(r => r.state !== 'sent').length;
    if (ok.length > room) toast(`Up to 50 at a time; ${ok.length - room} left out`);
    ok.slice(0, Math.max(0, room)).forEach(f => {
      if (f.size > 15e6) { toast(`${f.name} is over 15 MB`); return }
      if (BR.rows.some(r => r.file.name === f.name && r.file.size === f.size && r.state !== 'sent')) return;
      BR.rows.push({ k: ++BR.seq, file: f, url: URL.createObjectURL(f), state: 'reading', m: null, orderId: '', by: '', checked: false, err: '' });
    });
    paintBulk();
    pump();
  }
  let pumping = 0;
  async function pump() {
    while (pumping < 3) {
      const r = BR.rows.find(x => x.state === 'reading' && !x.busy);
      if (!r) return;
      r.busy = true; pumping++;
      (async () => {
        try {
          const type = r.file.type || (/\.pdf$/i.test(r.file.name) ? 'application/pdf' : /\.png$/i.test(r.file.name) ? 'image/png' : 'image/jpeg');
          r.m = await api('/reports/match', { method: 'POST', raw: true, headers: { 'content-type': type, 'x-file-name': r.file.name }, body: r.file });
          r.state = 'ready';
          if (r.m.best && BR.open.some(o => o.id === r.m.best)) { r.orderId = r.m.best; r.by = 'auto' }
          if (BR.pre && !r.orderId && BR.rows.length === 1) { r.orderId = BR.pre; r.by = 'staff' }
        } catch (e) { r.state = 'error'; r.err = e.message }
        r.busy = false; pumping--;
        paintBulk(); pump();
      })();
    }
  }
  function conflicts() {
    const n = {};
    BR.rows.filter(r => r.state !== 'sent' && r.orderId).forEach(r => n[r.orderId] = (n[r.orderId] || 0) + 1);
    return n;
  }
  function rowLevel(r) {
    if (r.by === 'staff') return 'staff';
    return r.m ? r.m.level : 'n';
  }
  function canCheck(r, dup) {
    if (r.state !== 'ready' || !r.orderId || dup[r.orderId] > 1) return false;
    return r.by === 'staff' || (r.m && r.m.level !== 'low');      // a low-confidence guess is never sendable until a person picks the booking
  }
  function paintBulk() {
    const w = $('#brw');
    if (!w) return;
    const dup = conflicts(), open = BR.open || [];
    BR.rows.forEach(r => { if (!canCheck(r, dup)) r.checked = false });
    if (!BR.rows.length) {
      w.innerHTML = `<div class="pt-card"><div class="pt-ch"><h2>Waiting for reports</h2><span class="pt-chip" style="cursor:default">${open.length} booking${open.length === 1 ? '' : 's'} open</span></div>
        ${open.filter(o => /collected|processing/.test(o.status)).slice(0, 8).map(o => `<div class="pt-sf"><span class="pt-av">${E(oname(o)[0] || '?')}</span><div><b>${E(oname(o))} · #${E(short(o.id))}</b><small>${E((o.items || []).map(i => i.name).join(', '))}${o.sampleId ? ' · sample ' + E(o.sampleId) : ''}</small></div></div>`).join('') || '<div class="pt-empty">No samples are waiting for a report right now.</div>'}</div>`;
      return;
    }
    const ready = BR.rows.filter(r => r.checked && r.state === 'ready').length, need = BR.rows.filter(r => r.state === 'ready' && !canCheck(r, dup)).length,
      reading = BR.rows.filter(r => r.state === 'reading').length, sent = BR.rows.filter(r => r.state === 'sent').length, sure = BR.rows.filter(r => r.state === 'ready' && !r.checked && r.by === 'auto' && r.m.level === 'high' && canCheck(r, dup)).length;
    const opts = (r) => {
      const cand = new Set((r.m && r.m.matches || []).map(x => x.orderId));
      const list = open.slice().sort((a, b) => (cand.has(b.id) - cand.has(a.id)) || (b.created - a.created));
      return `<option value="">Choose the booking…</option>` + list.map(o => `<option value="${E(o.id)}" ${o.id === r.orderId ? 'selected' : ''}>${cand.has(o.id) ? '★ ' : ''}${E(olabel(o))}</option>`).join('');
    };
    const why = r => {
      if (r.state === 'reading') return 'Reading…';
      if (r.state === 'error') return r.err;
      const hit = r.m.matches.find(x => x.orderId === r.orderId);
      if (r.by === 'staff' && r.orderId && !hit) return 'Nothing in the file points to this booking. Check the name on the report.';
      if (hit) return (r.by === 'auto' || r.m.level !== 'low' ? 'Found: ' : 'Weak clue only: ') + hit.why.join(', ');
      if (r.m.note) return r.m.note;
      const top = r.m.matches[0];
      return top ? `Possibly ${top.who || 'a booking'} (${top.why.join(', ')}) — not enough to be sure; choose the booking` : 'No name, phone, date of birth or ID found on it';
    };
    w.innerHTML = `<div class="pt-card"><div class="pt-ch"><h2>Check each match</h2><div style="display:flex;gap:8px;flex-wrap:wrap">${sure ? `<button class="pt-b" data-b="sure">Tick the ${sure} sure match${sure === 1 ? '' : 'es'}</button>` : ''}<button class="pt-b q" data-b="clear">Clear list</button></div></div>
      <table class="br-t"><thead><tr><th>Report</th><th>Booking</th><th>Match</th><th>Checked</th><th></th></tr></thead><tbody>
      ${BR.rows.map(r => {
        const lv = rowLevel(r), d2 = r.orderId && dup[r.orderId] > 1, ok = canCheck(r, dup);
        return `<tr data-k="${r.k}"><td class="f"><b title="${E(r.file.name)}">${E(r.file.name)}</b><small>${r.file.size >= 1e6 ? (r.file.size / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(r.file.size / 1024)) + ' KB'} · <a href="${r.url}" target="_blank" rel="noopener">Open</a>${r.m && !r.m.read && r.state === 'ready' ? ' · name only' : ''}</small></td>
          <td class="m">${r.state === 'sent' ? `<span class="br-done">Sent to ${E(r.sentTo)}</span>` : `<select data-o="${r.k}" aria-label="Booking for ${E(r.file.name)}" ${r.state !== 'ready' || BR.sending ? 'disabled' : ''}>${opts(r)}</select>`}${d2 ? '<span class="br-warn">Two files for one booking — keep one</span>' : ''}</td>
          <td class="c">${r.state === 'sent' ? '<span class="br-p high">Sent ✓</span>' : r.state === 'reading' ? '<span class="br-p n">Reading…</span>' : r.state === 'error' ? '<span class="br-p low">Could not read</span>' : `<span class="br-p ${lv}">${LVL[lv] || ''}</span>`}<span class="br-why">${E(r.state === 'sent' ? '' : why(r))}</span></td>
          <td class="k">${r.state === 'sent' ? '' : `<label class="br-ck ${ok ? '' : 'dis'}"><input type="checkbox" data-c="${r.k}" ${r.checked ? 'checked' : ''} ${ok && !BR.sending ? '' : 'disabled'}>${ok ? 'I checked it' : r.state === 'ready' ? (d2 ? 'Fix the duplicate' : 'Choose a booking') : ''}</label>`}</td>
          <td class="x">${r.state === 'sent' || BR.sending ? '' : `<button class="br-x" data-rm="${r.k}" aria-label="Remove ${E(r.file.name)}">×</button>`}</td></tr>`;
      }).join('')}</tbody></table></div>
      <div class="br-bar" role="status"><span><b>${ready} checked</b> · ${reading ? reading + ' reading · ' : ''}${need ? need + ' need a booking · ' : ''}${sent ? sent + ' sent' : 'none sent yet'}</span><button class="pt-b p" data-b="send" ${ready && !BR.sending ? '' : 'disabled'}>${BR.sending ? 'Sending…' : `Check and send${ready ? ' ' + ready : ''}`}</button></div>`;
  }
  function onBulkChange(e) {
    const s = e.target.closest('[data-o]'), c = e.target.closest('[data-c]');
    if (s) { const r = BR.rows.find(x => x.k === +s.dataset.o); if (!r) return; r.orderId = s.value; r.by = s.value ? (r.m && s.value === r.m.best ? 'auto' : 'staff') : ''; r.checked = false; paintBulk() }
    if (c) { const r = BR.rows.find(x => x.k === +c.dataset.c); if (r) { r.checked = c.checked; paintBulk() } }
  }
  async function onBulkClick(e) {
    const rm = e.target.closest('[data-rm]'), b = e.target.closest('[data-b]');
    if (rm) { const i = BR.rows.findIndex(x => x.k === +rm.dataset.rm); if (i >= 0) { URL.revokeObjectURL(BR.rows[i].url); BR.rows.splice(i, 1); paintBulk() } return }
    if (!b) return;
    if (b.dataset.b === 'clear') { if (BR.rows.some(r => r.state === 'ready') && !await uhConfirm('Clear the list? Reports not sent stay on your computer; nothing was sent.')) return; BR.rows.forEach(r => URL.revokeObjectURL(r.url)); BR.rows = []; paintBulk(); return }
    if (b.dataset.b === 'sure') { const dup = conflicts(); BR.rows.forEach(r => { if (r.state === 'ready' && r.by === 'auto' && r.m.level === 'high' && canCheck(r, dup)) r.checked = true }); paintBulk(); return }
    if (b.dataset.b === 'send') confirmSend();
  }
  function confirmSend() {
    const dup = conflicts(), go2 = BR.rows.filter(r => r.checked && r.state === 'ready' && canCheck(r, dup));
    if (!go2.length) return;
    const by = id => (BR.open || []).find(o => o.id === id);
    const d = sheet(`<h3 style="margin:0 0 4px;font-size:21px">Send ${go2.length} report${go2.length === 1 ? '' : 's'}?</h3><p style="font-size:14.5px;color:var(--mute);margin:0 0 12px">Each family is told at once and sees the report in their app. Check every line one last time.</p>
      <div style="max-height:44vh;overflow:auto;margin-bottom:12px">${go2.map(r => { const o = by(r.orderId) || {}; return `<div class="pt-sf"><span class="pt-av">${E(oname(o)[0] || '?')}</span><div><b>${E(oname(o))} · #${E(short(r.orderId))}</b><small>${E(r.file.name)} → ${E((o.items || []).map(i => i.name).join(', '))}</small></div><span class="br-p ${rowLevel(r)}">${LVL[rowLevel(r)]}</span></div>` }).join('')}</div>
      <label class="br-ck" style="white-space:normal;align-items:flex-start;font-weight:500"><input type="checkbox" id="brok" style="margin-top:2px">I have checked each report against the patient's name and sample. Signed by ${E(ME.user.name || ME.user.email)}.</label>
      <div class="uhdb" style="margin-top:14px"><button type="button" class="uhdn" data-x>Not yet</button><button type="button" class="uhdy" id="brgo" style="background:#1D5BD8" disabled>Send ${go2.length}</button></div>`);
    d.querySelector('[data-x]').onclick = () => d.remove();
    d.querySelector('#brok').onchange = e => { d.querySelector('#brgo').disabled = !e.target.checked };
    d.querySelector('#brgo').onclick = async () => { d.remove(); await sendAll(go2) };
  }
  async function sendAll(list) {
    BR.sending = true; paintBulk();
    let ok = 0;
    for (const r of list) {
      if (r.state !== 'ready') continue;
      try {
        const type = r.file.type || 'application/pdf';
        const o = await api(`/orders/${r.orderId}/report`, { method: 'PUT', raw: true, headers: { 'content-type': type, 'x-file-name': r.file.name }, body: r.file });
        r.state = 'sent'; r.sentTo = oname(o); r.checked = false; ok++;
      } catch (e) { r.checked = false; r.m = Object.assign({}, r.m, { note: 'Not sent: ' + e.message }); r.err = e.message }
      paintBulk();
    }
    BR.sending = false;
    toast(ok === list.length ? `${ok} report${ok === 1 ? '' : 's'} sent · the families have been told` : `${ok} of ${list.length} sent; the rest are still in the list`);
    await loadOpen(); paintBulk();
    if (typeof quietMe === 'function') quietMe();          // the side bar's report count, in place
  }

  /* ============================================================================================= EARNINGS */
  const EA = { p: 'week', sel: '' };
  function period(p) {
    const t = ist(), d0 = new Date(t.getFullYear(), t.getMonth(), t.getDate());
    const mon = new Date(d0); mon.setDate(d0.getDate() - ((d0.getDay() + 6) % 7));
    if (p === 'week') return [mon, d0, 'This week'];
    if (p === 'lweek') { const a = new Date(mon); a.setDate(mon.getDate() - 7); const b = new Date(mon); b.setDate(mon.getDate() - 1); return [a, b, 'Last week'] }
    if (p === 'month') return [new Date(d0.getFullYear(), d0.getMonth(), 1), d0, 'This month'];
    const a = new Date(d0.getFullYear(), d0.getMonth() - 1, 1), b = new Date(d0.getFullYear(), d0.getMonth(), 0);
    return [a, b, 'Last month'];
  }
  VIEWS.earnings = async () => {
    if (!MONEY()) { $('#main').innerHTML = head('Earnings', '') + '<div class="empty">Earnings are for the owner and managers.</div>'; return }
    const [a, b] = period(EA.p);
    const q = `frm=${ymd(a)}&to=${ymd(b)}`;
    $('#main').innerHTML = head('Earnings', 'Every completed order with its commission and what is owed which way, and each month’s payout as Urban Health recorded it.',
      `<a class="pt-b" href="/api/partner/ledger.csv?${q}" download>Download CSV</a>`, 'Business · earnings and payouts') +
      `<div class="pt"><div style="margin-bottom:14px"><div class="er-seg" role="tablist">${[['week', 'This week'], ['lweek', 'Last week'], ['month', 'This month'], ['lmonth', 'Last month']].map(([k, t]) => `<button role="tab" class="${EA.p === k ? 'on' : ''}" aria-selected="${EA.p === k}" data-p="${k}">${t}</button>`).join('')}</div></div>
       <div id="erw"><div class="pt-k">${[0, 1, 2, 3].map(() => '<div class="pt-kc pt-sk"></div>').join('')}</div><div class="pt-card pt-sk" style="height:300px"></div></div></div>`;
    $('#main').querySelectorAll('[data-p]').forEach(x => x.onclick = () => { EA.p = x.dataset.p; EA.sel = ''; VIEWS.earnings() });
    let L;
    try { L = await api('/ledger?' + q) } catch (e) { const w = $('#erw'); if (w) w.innerHTML = `<div class="empty">${E(e.message)}</div>`; return }
    if (!$('#erw')) return;
    paintEarn(L);
  };
  function payPill(p) {
    if (!p) return '';
    if (p.status === 'paid') return `<span class="br-p high">Paid ${E(new Date(p.at * 1000).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }))}</span>${p.ref ? `<small>Ref ${E(p.ref)}</small>` : ''}`;
    if (p.status === 'written_off') return '<span class="br-p n">Written off</span>';
    if (p.status === 'held') return `<span class="br-p medium">On hold</span>${p.note ? `<small>${E(p.note)}</small>` : ''}`;
    if (p.status === 'open') return '<span class="br-p n">Month running</span>';
    return '<span class="br-p medium">Payout pending</span>';
  }
  function paintEarn(L) {
    const t = L.totals, days = L.days, max = Math.max(1, ...days.map(x => x.gross)), sel = EA.sel;
    const rows = sel ? L.orders.filter(o => o.day === sel) : L.orders;
    const dl = k => new Date(k + 'T00:00:00').toLocaleDateString('en-IN', { weekday: days.length <= 7 ? 'short' : undefined, day: 'numeric', month: days.length <= 7 ? undefined : 'short' });
    $('#erw').innerHTML = `<div class="pt-k">
        <div class="pt-kc"><small>Completed orders</small><b>${R0(t.gross)}</b><span>${t.orders} order${t.orders === 1 ? '' : 's'} · ${R0(t.cash)} cash, ${R0(t.online)} online</span></div>
        <div class="pt-kc"><small>Commission ${E(String(L.feePct))}%</small><b>${R0(t.fee)}</b><span>${L.agreed ? 'Your agreed rate' : 'Platform rate'} on app orders</span></div>
        <div class="pt-kc hot"><small>Your earning</small><b>${R0(t.net)}</b><span>After commission</span></div>
        <div class="pt-kc"><small>Refunds</small><b>${R0(t.refunds)}</b><span>${t.refundsN ? t.refundsN + ' refunded · not income' : 'None in this period'}</span></div></div>
      <div class="pt-g"><div class="pt-col">
        <section class="pt-card er-o1"><div class="pt-ch"><h2>By day</h2>${sel ? `<button class="pt-b q" data-d="">Show all days</button>` : '<span class="pt-foot" style="margin:0">Tap a day to see its orders</span>'}</div>
          <div class="er-bars">${days.map(x => `<button class="${sel === x.day ? 'on' : ''}" data-d="${x.day}" aria-label="${E(dl(x.day))}: ${R0(x.gross)}"><em>${x.gross ? R0(x.gross) : ''}</em><i style="height:${Math.round(x.gross / max * 100)}%"></i><small>${E(days.length > 10 ? x.day.slice(8) : dl(x.day))}</small></button>`).join('')}</div></section>
        <section class="pt-card er-o5"><div class="pt-ch"><h2>${sel ? E(dl(sel)) : 'Orders'} <span style="font-size:14px;color:var(--mute);font-weight:500">${rows.length}</span></h2></div>
          ${rows.length ? `<table class="er-t"><thead><tr><th>Order</th><th class="hide">Paid by</th><th class="n">Amount</th><th class="n">Commission</th><th class="n">Yours</th><th>Payout</th></tr></thead><tbody>
          ${rows.map(o => `<tr><td><b>${E(o.who || 'Family')} · #${E(short(o.id))}</b><small>${E(new Date(o.t * 1000).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }))} · ${E(o.items || (o.kind === 'lab' ? 'Lab tests' : 'Medicines'))}</small></td>
            <td class="hide">${o.payment === 'cash' ? 'Cash' : 'Online'}</td>
            <td class="n">${o.refund ? `<s>${R0(o.amount)}</s><small>refunded</small>` : R0(o.amount)}</td><td class="n cm">${o.refund ? '—' : R2(o.fee)}<small>${o.refund ? '' : o.payment === 'cash' ? 'you owe us' : 'kept by us'}</small></td>
            <td class="n"><b>${o.refund ? '—' : R2(o.net)}</b></td><td>${o.refund ? '<span class="br-p n">Refunded</span>' : payPill(o.payout)}</td></tr>`).join('')}</tbody></table>`
          : '<div class="pt-empty">No completed orders in this period. A booking counts once its report is with the family; a medicine order once it is delivered.</div>'}</section></div>
      <div class="pt-col">
        <section class="pt-card er-o2"><div class="pt-ch"><h2>Which way the money goes</h2></div><div class="er-flow" style="grid-template-columns:1fr">
          <div><small>We owe you</small><b>${R0(t.weOweYou)}</b><span>Paid online, less ${E(String(L.feePct))}%</span></div>
          <div><small>You owe us</small><b>${R0(t.youOweUs)}</b><span>${E(String(L.feePct))}% of the cash you took at the door</span></div>
          <div><small>Net for this period</small><b>${R0(t.weOweYou - t.youOweUs)}</b><span>${t.weOweYou - t.youOweUs >= 0 ? 'To you' : 'From you'}, settled monthly</span></div></div></section>
        <section class="pt-card er-o3"><div class="pt-ch"><h2>Payouts</h2>${L.bank ? `<span class="pt-foot" style="margin:0">To ${E(L.bank.name || 'your bank')} ••${E(L.bank.last4)}</span>` : ''}</div>
          ${L.months.map(m => `<div class="er-pm"><div><b>${E(new Date(m.month + '-01T00:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' }))}</b><small>${m.orders} orders · statement ${m.net >= 0 ? R0(m.net) + ' to you' : R0(-m.net) + ' from you'}</small></div><div style="flex:none;text-align:right">${payPill(m.payout)}</div></div>`).join('')}
          <p class="pt-foot">Payouts are settled once a month by Urban Health against your statement. A month shows Paid with the bank reference only once the transfer is recorded.${L.bank ? '' : ' Add your bank account in Profile so a payout can be made.'}</p></section>
        ${L.op ? `<section class="pt-card er-o4"><div class="pt-ch"><h2>OP consultation fees</h2></div><div class="er-flow" style="grid-template-columns:1fr">
          <div><small>Paid at your desk</small><b>${R0(L.op.desk.amount)}</b><span>${L.op.desk.n} visit${L.op.desk.n === 1 ? '' : 's'} · no commission</span></div>
          <div><small>Paid ahead in the app</small><b>${R0(L.op.online.amount)}</b><span>${L.op.online.n} visit${L.op.online.n === 1 ? '' : 's'} · held by Urban Health, payout pending — not yet in the monthly statement</span></div></div></section>` : ''}
      </div></div>
      <p class="pt-foot">Counted on the day an order was placed, exactly as your monthly statement is. Refunds are not income. Questions about a figure: partner@urbanhealth.in.</p>`;
    $('#erw').querySelectorAll('[data-d]').forEach(x => x.onclick = () => { EA.sel = EA.sel === x.dataset.d ? '' : x.dataset.d; paintEarn(L) });
  }

  /* ============================================================================================ PHONE COUNTER */
  const QC = { doc: '', docs: [], q: null, busy: false, timer: 0, late: 15 };
  window.QCstate = QC;
  VIEWS.qc = () => {
    document.body.classList.add('qc-on');
    const m = $('#main');
    m.innerHTML = `<div class="qc" id="qc"><div class="qc-top"><button class="qc-back" data-q="back" aria-label="Back">‹</button><button class="qc-doc" data-q="doc" aria-haspopup="dialog"><span><b id="qcdn">Loading…</b><small id="qcds">Doctor</small></span><span aria-hidden="true">▾</span></button><div class="qc-w" aria-live="polite"><b id="qcwn">–</b><small>waiting</small></div></div>
      <div class="qc-now idle" id="qcnow"><small>Now</small><big id="qcno">—</big><strong id="qcnm">&nbsp;</strong><span id="qcst">&nbsp;</span><i class="qc-late" id="qclt" hidden></i></div>
      <div class="qc-next" id="qcnx"></div>
      <div class="qc-pad">
        <button class="qc-btn skip" data-q="skip" disabled>Skip<small>not at the room</small></button>
        <button class="qc-btn in" data-q="in" disabled>Patient arrived<small>in with the doctor</small></button>
        <button class="qc-btn done" data-q="done" disabled>Mark done<small>consult over</small></button>
        <button class="qc-btn late" data-q="late">Running late<small id="qclts">tell those waiting</small></button>
        <button class="qc-btn walk" data-q="walk">+ Walk-in<small>give a number</small></button>
        <button class="qc-btn walk" data-q="book" ${KIND() === 'hospital' ? '' : 'hidden'}>Check in<small>booked patients</small></button>
        <button class="qc-btn call" data-q="next" disabled>Call next<small id="qcns">&nbsp;</small></button>
      </div></div>`;
    $('#qc').addEventListener('click', onQc);
    qcLoad(true);
  };
  /* leaving the counter gives the page its bar back */
  const _render2 = window.render;
  window.render = function () { if (view !== 'qc') document.body.classList.remove('qc-on'); return _render2.apply(this, arguments) };

  async function qcLoad(first) {
    clearTimeout(QC.timer);
    if (view !== 'qc' || !$('#qc')) return;
    try {
      const r = await api('/doctors', { quiet: true });
      QC.docs = (r.doctors || []).filter(d => d.active !== false);
      if (!QC.docs.length) { $('#qcdn').textContent = 'No doctors yet'; $('#qcds').textContent = 'Urban Health adds doctors'; return }
      if (!QC.doc || !QC.docs.some(d => d.id === QC.doc)) QC.doc = (ME.user.role === 'doctor' && QC.docs.some(d => d.id === ME.user.id)) ? ME.user.id
        : (QC.docs.slice().sort((a, b) => (b.withNow ? 1 : 0) - (a.withNow ? 1 : 0) || b.waiting - a.waiting)[0].id);
      QC.q = await api('/queue?doctor=' + encodeURIComponent(QC.doc), { quiet: true });
      qcPaint();
    } catch (e) { if (first) toast(e.message) }
    if (view === 'qc') QC.timer = setTimeout(() => qcLoad(), document.hidden ? 30000 : 8000);
  }
  const txt = (id, v) => { const el = document.getElementById(id); if (el && el.textContent !== v) el.textContent = v };
  function qcCur() { return QC.q && QC.q.tokens.find(t => t.state === 'called' || t.state === 'in') }
  function qcPaint() {
    const q = QC.q, d = QC.docs.find(x => x.id === QC.doc) || {};
    if (!q || !$('#qc')) return;
    const cur = qcCur(), wait = q.tokens.filter(t => t.state === 'waiting');
    const nxt = wait.slice().sort((a, b) => rank(a.priority) - rank(b.priority) || a.number - b.number)[0];
    txt('qcdn', d.name || q.doctor.name); txt('qcds', `${d.specialty || q.doctor.specialty || 'Doctor'}${QC.docs.length > 1 ? ' · tap to switch' : ''}`);
    txt('qcwn', String(q.waiting));
    const now = $('#qcnow'); now.classList.toggle('idle', !cur);
    txt('qcno', cur ? String(cur.number) : '—');
    txt('qcnm', cur ? (cur.member || 'Patient') : (wait.length ? 'Nobody in the room' : 'Queue is clear'));
    txt('qcst', cur ? (cur.state === 'in' ? `With the doctor since ${hm(cur.startedAt || cur.calledAt)}` : `Called ${hm(cur.calledAt)} · waiting to come in`) : (nxt ? `Next is ${nxt.number}` : `${q.seen} seen today`));
    const lt = $('#qclt'); lt.hidden = !q.late; if (q.late) txt('qclt', `${q.late.min} min late`);
    txt('qclts', q.late ? `now ${q.late.min} min · change` : 'tell those waiting');
    const nx = wait.slice(0, 8).map(t => `<i>${t.number} · ${E((t.member || '').split(' ')[0])}${t.priority ? ' ★' : ''}</i>`).join('');
    patch('qcnx', wait.length ? `<span>Up next</span>${nx}${wait.length > 8 ? `<i>+${wait.length - 8}</i>` : ''}` : '<span>Nobody waiting</span>');
    const set = (k, on) => { const b = $(`#qc [data-q="${k}"]`); if (b && !b.hasAttribute('aria-busy')) b.disabled = !on };
    set('skip', !!cur); set('in', cur && cur.state === 'called'); set('done', !!cur); set('next', !!nxt || !!cur);
    txt('qcns', nxt ? `${cur ? 'finish ' + cur.number + ' and ' : ''}call ${nxt.number} · ${(nxt.member || '').split(' ')[0]}` : cur ? `finish ${cur.number} · nobody else waiting` : 'nobody waiting');
  }
  const rank = p => ({ emergency: 0, pregnant: 1, disability: 1, senior: 2 })[p] ?? 3;

  async function qcDo(btn, fn) {
    if (QC.busy) return;                       // one tap at a time: a second tap while the first is on its way is ignored
    QC.busy = true; buzz(15);
    if (btn) { btn.setAttribute('aria-busy', 'true') }
    try { await fn(); buzz([10, 40, 10]) } catch (e) { buzz(80); toast(e.message) }
    finally {
      setTimeout(() => { QC.busy = false; if (btn) btn.removeAttribute('aria-busy'); qcPaint() }, 450);   // a double tap lands inside this and does nothing
      await qcLoad();
    }
  }
  async function onQc(e) {
    const b = e.target.closest('[data-q]');
    if (!b) return;
    const k = b.dataset.q, cur = qcCur();
    if (k === 'back') { document.body.classList.remove('qc-on'); view = KIND() === 'hospital' ? 'today' : 'today'; render(); return }
    if (k === 'doc') return qcDocs();
    if (k === 'walk') return qcWalk();
    if (k === 'late') return qcLate();
    if (k === 'book') return qcBook();
    if (k === 'next') return qcDo(b, async () => { const r = await api('/queue/next?doctor=' + encodeURIComponent(QC.doc), { method: 'POST' }); toast(r.called ? `Token ${r.called.number} · ${r.called.member || ''} called` : 'Finished · nobody else is waiting') });
    if (!cur) return;
    if (k === 'in') return qcDo(b, () => api(`/queue/${cur.id}/move`, { method: 'POST', body: { to: 'in' } }));
    if (k === 'done') return qcDo(b, async () => { if (cur.state === 'called') await api(`/queue/${cur.id}/move`, { method: 'POST', body: { to: 'in' } }); await api(`/queue/${cur.id}/move`, { method: 'POST', body: { to: 'done' } }); toast(`Token ${cur.number} done`) });
    if (k === 'skip') {
      if (!await uhConfirm(`Pass over token ${cur.number}${cur.member ? ' · ' + cur.member : ''}? They are told to ask at the counter to be put back.`)) return;
      return qcDo(b, () => api(`/queue/${cur.id}/move`, { method: 'POST', body: { to: 'skipped' } }));
    }
  }
  function qcSheet(html) {
    const d = document.createElement('div');
    d.className = 'qc-sheet';
    d.innerHTML = `<div class="qc-sh" role="dialog" aria-modal="true">${html}</div>`;
    d.onclick = e => { if (e.target === d) d.remove() };
    document.body.appendChild(d);
    return d;
  }
  function qcDocs() {
    if (QC.docs.length < 2) { toast(QC.docs.length ? 'Only one doctor here today' : 'No doctors yet'); return }
    const d = qcSheet(`<h3>Whose queue?</h3>${QC.docs.map(x => `<button class="qc-opt ${x.id === QC.doc ? 'on' : ''}" data-d="${E(x.id)}"><span><b>${E(x.name)}</b><small>${E(x.specialty || 'Doctor')}${x.withNow ? ' · token ' + x.withNow + ' in' : ''}</small></span><em>${x.waiting}</em></button>`).join('')}`);
    d.querySelectorAll('[data-d]').forEach(b => b.onclick = () => { buzz(); QC.doc = b.dataset.d; QC.q = null; d.remove(); qcLoad(true) });
  }
  function qcLate() {
    const q = QC.q || {};
    const d = qcSheet(`<h3>${q.late ? `Running ${q.late.min} min late` : 'Running late?'}</h3><p style="margin:-4px 0 12px;color:var(--mute);font-size:14.5px">${q.waiting ? `The ${q.waiting} famil${q.waiting === 1 ? 'y' : 'ies'} waiting are told the new time, once, in the app${' '}or on WhatsApp if they said yes.` : 'Nobody is waiting to tell right now.'}</p>
      <div class="qc-lt">${[10, 15, 20, 30, 45, 60].map(m => `<button class="qc-btn late" data-m="${m}">${m} min</button>`).join('')}</div>
      <div class="qc-row">${q.late ? '<button class="qc-btn" data-m="0">Back on time</button>' : ''}<button class="qc-btn" data-x>Cancel</button></div>`);
    d.querySelector('[data-x]').onclick = () => d.remove();
    d.querySelectorAll('[data-m]').forEach(b => b.onclick = () => { const m = +b.dataset.m; d.remove(); qcDo(null, async () => { const r = await api('/queue/late', { method: 'POST', body: { doctor: QC.doc, minutes: m } }); toast(m ? `Told ${r.told} famil${r.told === 1 ? 'y' : 'ies'}` : 'Marked on time') }) });
  }
  function qcWalk() {
    const d = qcSheet(`<h3>Add a walk-in</h3><form id="qcwf"><label for="qwn">Name, as the room should call it</label><input id="qwn" type="text" required maxlength="80" autocomplete="off" enterkeyhint="next">
      <label for="qwp">Mobile (optional)</label><input id="qwp" type="tel" inputmode="numeric" maxlength="14" autocomplete="off">
      <label for="qwy">Reason (optional)</label><input id="qwy" type="text" maxlength="160" autocomplete="off">
      <label class="qc-wa" style="margin-top:12px"><input type="checkbox" id="qww"><span>They want token updates on WhatsApp<small>Ask the patient first. Only their token number is sent, never their name or reason.</small></span></label>
      <div class="qc-row"><button type="button" class="qc-btn" data-x>Cancel</button><button class="qc-btn call" style="grid-column:auto">Give a number</button></div></form>`);
    d.querySelector('[data-x]').onclick = () => d.remove();
    setTimeout(() => d.querySelector('#qwn').focus(), 80);
    const f = d.querySelector('#qcwf');
    f.onsubmit = e => {
      e.preventDefault();
      const name = d.querySelector('#qwn').value.trim(), phone = d.querySelector('#qwp').value.trim(), wa = d.querySelector('#qww').checked;
      if (!name) return;
      if (wa && phone.replace(/\D/g, '').length < 10) { toast('Add their 10-digit mobile for WhatsApp updates'); return }
      const sb = f.querySelector('.call'); sb.disabled = true;
      qcDo(null, async () => {
        try { const t = await api('/queue/add', { method: 'POST', body: { store: ME.store.id, doctor: QC.doc, member: name, phone, why: d.querySelector('#qwy').value.trim(), wa: wa && !!phone } }); d.remove(); qcToken(t) }
        catch (x) { sb.disabled = false; throw x }
      });
    };
  }
  function qcToken(t) {
    const d = qcSheet(`<div style="text-align:center;padding:10px 0 4px"><small style="font-size:14px;font-weight:600;color:var(--mute)">Token for ${E(t.member)}</small><div style="font-size:96px;font-weight:800;letter-spacing:-.05em;line-height:1;color:#1D5BD8">${t.number}</div><p style="color:var(--mute);margin:6px 0 0">Write it on the slip. ${t.ahead === 0 ? 'They are next.' : ''}</p></div><div class="qc-row"><button class="qc-btn call" data-x>Done</button></div>`);
    d.querySelector('[data-x]').onclick = () => d.remove();
  }
  async function qcBook() {
    let r;
    try { r = await api('/hos/today') } catch (e) { toast(e.message); return }
    const list = (r.arrivals || []);
    const d = qcSheet(`<h3>Booked for today</h3>${list.length ? list.map(a => `<button class="qc-opt" data-a="${E(a.id)}"><span><b>${E(a.name)}</b><small>${E(a.time || '')}${a.doctor ? ' · ' + E(a.doctor) : ''}${a.late ? ' · slot passed' : ''}${a.paid ? ' · paid' : ''}</small></span><em style="background:#E7F6EC;color:#116634">Check in</em></button>`).join('') : '<p style="color:var(--mute)">Everyone booked for today has arrived.</p>'}<div class="qc-row"><button class="qc-btn" data-x>Close</button></div>`);
    d.querySelector('[data-x]').onclick = () => d.remove();
    d.querySelectorAll('[data-a]').forEach(b => b.onclick = () => { if (b.disabled) return; b.disabled = true; qcDo(null, async () => { try { const t = await api(`/hos/appointments/${b.dataset.a}/checkin`, { method: 'POST', body: { doctor: '', priority: '' } }); d.remove(); qcToken(t) } catch (x) { b.disabled = false; throw x } }) });
  }

  /* the OP queue on a phone is this counter; on a computer it is still the hospital desk */
  VIEWS.queue = () => { if (innerWidth <= 860) return VIEWS.qc(); location.href = '/desk' };
  VIEWS.follows = () => window.dkClinicToday ? window.dkClinicToday() : ($('#main').innerHTML = '<div class="empty">Follow-ups are not available.</div>');
})();
