/* Urban Health — Food & Move (the Food tab and its pages).
   Loaded before the app script: it only defines functions and styles; the app calls foodView, foodHead, foodPills,
   foodRail and foodHome. Every page opener is named open* so the app's back stack wraps it like its own pages.
   Server: api/food.py. Plan: "Urban Health — Daily Food & Fitness" (doc) and the Food & Move canvas, screens 1–21. */
'use strict';
const FD = { d: {}, w: {}, fam: null, famAt: 0, ld: {}, tray: null, mv: null, dishes: null, goalSel: null };
const FDSLOTS = ['breakfast', 'lunch', 'snack', 'dinner'];
const FDSLOTN = { breakfast: 'Breakfast', lunch: 'Lunch', snack: 'Snack', dinner: 'Dinner' };
const FDACC = { eat: '#2F5BFF', lose: '#1A7F37', gain: '#C2410C', gainw: '#C2410C', strength: '#C2410C', preg: '#A33A63', mother: '#5E5CE6', growth: '#0E7490' };
const FDFIT = { good: ['Good fit', 'fdx-g'], okay: ['Okay', 'fdx-o'], easy: ['Go easy', 'fdx-e'], no: ['Not for you', 'fdx-n'] };
const FDI = {
  cam: '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
  fork: '<path d="M7 3v8M5 3v5a2 2 0 0 0 4 0V3M7 11v10M17 3c-2 2-2 6 0 8v10"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
  list: '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>',
  img: '<rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="2"/><path d="M21 16l-5-5-8 8"/>',
  tick: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  flame: '<path d="M12 3c1 4 5 5 5 10a5 5 0 0 1-10 0c0-3 2-4 2-7 2 1 3 3 3 3"/>',
  spark: '<path d="M12 3l2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2z"/>',
  warn: '<circle cx="12" cy="12" r="9"/><path d="M12 7v6M12 16.5v.5"/>',
  pill: '<rect x="3" y="9" width="18" height="7" rx="3.5" transform="rotate(-45 12 12.5)"/>',
  leaf: '<path d="M5 19c0-9 6-14 15-15-1 9-6 15-15 15zm0 0l7-7"/>',
  play: '<path d="M8 5v14l11-7z"/>',
  clock: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>',
  off: '<path d="M2 8.5a15 15 0 0 1 20 0M5 12a10 10 0 0 1 14 0M8.5 15.5a5 5 0 0 1 7 0M12 19h.01M3 3l18 18"/>',
  people: '<circle cx="9" cy="8" r="3.2"/><path d="M3 20c0-3.3 2.7-5.5 6-5.5s6 2.2 6 5.5M16 4.5a3 3 0 0 1 0 6M18 14.6c1.8.6 3 2.4 3 4.9"/>',
  bag: '<path d="M5 8h14l-1 12H6z"/><path d="M9 8a3 3 0 0 1 6 0"/>',
  chat: '<path d="M4 5h16v11H9l-5 4z"/>',
  body: '<circle cx="12" cy="5" r="2.5"/><path d="M12 8v6M8 10l4-2 4 2M10 21l2-7 2 7"/>',
  run: '<circle cx="14" cy="4.5" r="2"/><path d="M8 21l3-6 3 2v5M6 11l3-3h4l2 4 3 1"/>',
  cal: '<rect x="4" y="5" width="16" height="15" rx="3"/><path d="M4 10h16M9 3v4M15 3v4"/>',
  chev: '<path d="M9 5l7 7-7 7"/>',
  minus: '<path d="M6 12h12"/>',
  plus: '<path d="M12 6v12M6 12h12"/>'
};
const ORG_IMG = { sugar: ['/a/gb-pancreas.3ba5cab8.webp', 'Pancreas', 'sugar'], lipids: ['/a/gb-heart.7fdc0804.webp', 'Heart', 'cholesterol'],
  kidney: ['/a/gb-kidney.6522ea68.webp', 'Kidneys', 'kidney values'], uric: ['/a/gb-kidney.6522ea68.webp', 'Kidneys', 'uric acid'] };

/* ---------------------------------------------------------------- styles (scoped: every class starts fd-) */
function fdCss() {
  if (document.getElementById('fdcss')) return;
  const s = document.createElement('style'); s.id = 'fdcss';
  s.textContent = `
.fd{--fa:#2F5BFF;--fat:#EAF0FF;display:flex;flex-direction:column;gap:12px;min-width:0}
.fd *{box-sizing:border-box}
.fd-c{background:#fff;border-radius:24px;padding:16px;min-width:0}
.fd-h{display:flex;align-items:baseline;justify-content:space-between;gap:10px;margin-bottom:8px}
.fd-h b{font-size:16px;font-weight:700;letter-spacing:-.01em}.fd-h small{font-size:12.5px;color:#5C5E66}
.fd-rings{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;text-align:center;min-height:136px;align-items:start}
.fd-ring{display:flex;flex-direction:column;align-items:center;gap:4px;min-width:0}
.fd-ring b{font-size:16px;font-weight:700;line-height:1.1}.fd-ring small{font-size:12.5px;color:#5C5E66;line-height:1.25}
.fd-parts{display:flex;gap:16px;align-items:center}
.fd-parts ul{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:7px;flex:1;min-width:0}
.fd-parts li{display:flex;gap:8px;align-items:center;font-size:14px;line-height:1.3}
.fd-parts li i{width:11px;height:11px;border-radius:6px;flex:none;background:var(--fa)}
.fd-parts li.fdx-no{color:#5C5E66}.fd-parts li.fdx-no i{background:none;border:2px solid var(--fa)}
.fd-note{display:flex;gap:10px;align-items:flex-start;background:var(--fat);border-radius:18px;padding:12px 14px;font-size:14px;line-height:1.4;color:#1D2433}
.fd-note svg{flex:none;margin-top:1px}
.fd-tl{padding:4px 16px}
.fd-row{position:relative;display:flex;align-items:center;gap:12px;padding:12px 0;border:0;background:none;width:100%;text-align:left;font:inherit;color:inherit;min-height:64px}
.fd-row+.fd-row{border-top:1px solid #EFEFEC}
.fd-row .fdx-ic{width:38px;height:38px;border-radius:19px;display:grid;place-items:center;flex:none;background:#F2F2EF}
.fd-row .fdx-ic.fdx-dn{background:#E5F4E4}.fd-row .fdx-ic.fdx-md{background:#EEF2FF}.fd-row .fdx-ic.fdx-wt{background:#FFF4E5}
.fd-row .fdx-ic.fdx-em{background:none;border:2px dashed #C7C7CC}
.fd-row .fdx-tx{flex:1;min-width:0}.fd-row .fdx-tx b{display:block;font-size:15.5px;font-weight:600;line-height:1.3}
.fd-row .fdx-tx small{display:block;font-size:13.5px;color:#5C5E66;line-height:1.35;margin-top:1px;overflow-wrap:anywhere}
.fd-row .fdx-en{font-size:14px;font-weight:600;flex:none;text-align:right;min-width:44px}
.fd-add{height:36px;padding:0 14px;border-radius:18px;border:0;background:var(--fat);color:var(--fa);font:inherit;font-size:14px;font-weight:600;flex:none;cursor:pointer}
.fd-idea{display:flex;gap:14px;align-items:center;background:#111214;color:#fff;border-radius:24px;padding:16px;border:0;width:100%;text-align:left;font:inherit;cursor:pointer;min-height:96px}
.fd-idea .fdx-th{width:64px;height:64px;border-radius:18px;background:#2A2420;display:grid;place-items:center;flex:none}
.fd-idea .fdx-tx{flex:1;min-width:0}.fd-idea small.fdx-k{display:block;font-size:12px;font-weight:600;letter-spacing:.06em;color:#A3A6AE}
.fd-idea b{display:block;font-size:16.5px;margin:2px 0;line-height:1.25}.fd-idea small.fdx-s{font-size:13px;color:#C9CBD1;line-height:1.35}
.fd-idea .fdx-go{width:42px;height:42px;border-radius:21px;background:#fff;display:grid;place-items:center;flex:none}
.fd-strk{display:flex;align-items:center;gap:8px;padding:2px 4px;font-size:14px;color:#5C5E66;line-height:1.35}
.fd-strk b{color:#111214}
.fd-act .fd-btn{height:48px;font-size:15.5px;white-space:nowrap}
body.railon .fd-act{display:none}
.fd-btn{height:52px;border-radius:26px;border:0;background:var(--fa);color:#fff;font:inherit;font-size:16px;font-weight:600;padding:0 22px;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:8px;text-decoration:none}
.fd-btn.fdx-sec{background:#fff;color:#111214;box-shadow:inset 0 0 0 1px #E3E3DF}.fd-btn.fdx-w{width:100%}
.fd-btn[disabled]{opacity:.55;cursor:default}
.fd-chips{display:flex;flex-wrap:wrap;gap:8px}
.fd-chip{height:40px;padding:0 16px;border-radius:20px;border:0;background:#fff;font:inherit;font-size:15px;font-weight:500;color:#111214;cursor:pointer;box-shadow:inset 0 0 0 1px #E3E3DF}
.fd-chip.fdx-on{background:#111214;color:#fff;box-shadow:none;font-weight:600}
.fd-opt{width:100%;display:flex;gap:14px;align-items:center;padding:14px 0;border:0;background:none;text-align:left;font:inherit;color:inherit;cursor:pointer}
.fd-opt+.fd-opt{border-top:1px solid #EFEFEC}
.fd-opt .fdx-rd{width:24px;height:24px;border-radius:12px;border:2px solid #C7C7CC;flex:none;display:grid;place-items:center}
.fd-opt.fdx-on .fdx-rd{background:var(--fa);border-color:var(--fa)}
.fd-opt .fdx-tx{flex:1;min-width:0}.fd-opt b{display:block;font-size:16.5px}.fd-opt small{display:block;font-size:14px;color:#5C5E66;line-height:1.35}
.fd-seg{display:grid;gap:4px;background:#E7E7E3;border-radius:22px;padding:4px}
.fd-seg button{height:38px;border-radius:19px;border:0;background:none;font:inherit;font-size:14.5px;font-weight:500;color:#111214;cursor:pointer;padding:0 6px}
.fd-seg button.fdx-on{background:#fff;font-weight:600;box-shadow:0 1px 3px rgba(0,0,0,.1)}
.fd-sect{font-size:13px;font-weight:600;color:#5C5E66;margin:6px 4px -2px;letter-spacing:.02em;text-transform:uppercase}
.fd-badge{display:inline-flex;align-items:center;gap:4px;padding:4px 10px;border-radius:12px;font-size:12px;font-weight:600;white-space:nowrap}
.fd-badge.fdx-g{background:#E5F4E4;color:#11602A}.fd-badge.fdx-o{background:#F2F2EF;color:#3A3C42}.fd-badge.fdx-e{background:#FFF4E5;color:#8A4B00}.fd-badge.fdx-n{background:#FDECEA;color:#A31D12}
.fd-badge.fdx-s{background:#EEF2FF;color:#1E3A8A}
.fd-dl{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));text-align:center;gap:4px}
.fd-dl b{display:block;font-size:17px;white-space:nowrap;letter-spacing:-.01em}.fd-dl small{font-size:12px;color:#5C5E66}
.fd-why{display:flex;gap:10px;padding:7px 0;font-size:14.5px;line-height:1.4}.fd-why svg{flex:none;margin-top:2px}
.fd-step{display:flex;gap:12px;padding:8px 0;font-size:15px;line-height:1.45}.fd-step i{width:26px;height:26px;border-radius:13px;background:#F2F2EF;font-style:normal;font-size:13px;font-weight:700;display:grid;place-items:center;flex:none}
.fd-vid{position:relative;height:180px;border-radius:22px;background:#1C1A18;display:grid;place-items:center;color:#D6D2CA;overflow:hidden;text-align:center;padding:20px}
.fd-vid iframe{position:absolute;inset:0;width:100%;height:100%;border:0}
.fd-item{display:flex;align-items:center;gap:10px;padding:10px 0}.fd-item+.fd-item{border-top:1px solid #EFEFEC}
.fd-item .fdx-tx{flex:1;min-width:0}.fd-item b{display:block;font-size:15.5px}.fd-item small{display:block;font-size:13px;color:#5C5E66}
.fd-qty{display:flex;align-items:center;gap:6px;flex:none}.fd-qty button{width:36px;height:36px;border-radius:18px;border:0;background:#F2F2EF;display:grid;place-items:center;cursor:pointer}
.fd-qty span{min-width:28px;text-align:center;font-weight:600;font-size:14.5px}
.fd-sk{background:linear-gradient(90deg,#EBEBE7 0%,#F4F4F1 50%,#EBEBE7 100%);background-size:200% 100%;animation:fdsk 1.4s linear infinite;border-radius:12px}
@keyframes fdsk{to{background-position:-200% 0}}
@media (prefers-reduced-motion:reduce){.fd-sk{animation:none}}
.fd-empty{text-align:center;display:flex;flex-direction:column;align-items:center;gap:10px;padding:24px 18px}
.fd-empty .fdx-ei{width:72px;height:72px;border-radius:36px;background:var(--fat);display:grid;place-items:center}
.fd-empty b{font-size:18px}.fd-empty p{margin:0;font-size:14.5px;color:#5C5E66;line-height:1.45;max-width:300px}
.fd-off{display:flex;gap:10px;align-items:center;background:#111214;color:#fff;border-radius:18px;padding:11px 14px;font-size:13.5px;line-height:1.35}
.fd-wk{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:6px}
.fd-wk button{height:54px;border-radius:18px;border:0;background:#fff;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:1px;font:inherit;color:#111214;cursor:pointer;min-width:0}
.fd-wk button small{font-size:11px;font-weight:600;color:#5C5E66}.fd-wk button b{font-size:15px}
.fd-wk button.fdx-on{background:var(--fa);color:#fff}.fd-wk button.fdx-on small{color:rgba(255,255,255,.8)}
.fd-bars{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:10px;align-items:end;height:86px}
.fd-bars i{display:block;border-radius:8px;background:var(--fa);min-height:6px}.fd-bars i.fdx-z{background:#E3E3DF}
.fd-bard{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:10px;text-align:center;font-size:12px;color:#5C5E66;margin-top:6px}
.fd-bard .fdx-t{color:#111214;font-weight:700}
.fd-mv{display:flex;align-items:center;gap:12px;padding:11px 0}.fd-mv+.fd-mv{border-top:1px solid #EFEFEC}
.fd-mv b{flex:1;min-width:0;font-size:15.5px;font-weight:600}.fd-mv i{width:22px;font-style:normal;font-weight:700;color:#5C5E66;font-size:14px}
.fd-mv span{font-size:13.5px;color:#5C5E66;flex:none}
.fd-bmi{position:relative;height:10px;border-radius:5px;display:flex;overflow:hidden}
.fd-bmik{position:relative;height:0}.fd-bmik span{position:absolute;top:-17px;width:14px;height:14px;border-radius:7px;background:#111214;border:3px solid #fff;margin-left:-7px}
.fd-bmil{display:flex;justify-content:space-between;font-size:11.5px;color:#5C5E66;margin-top:8px;gap:4px}
.fd-stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.fd-stats>*{background:#fff;border-radius:20px;padding:12px;border:0;text-align:left;font:inherit;color:inherit;min-width:0}
.fd-stats small{display:block;font-size:12px;color:#5C5E66}.fd-stats b{font-size:17px}
.fd-range{width:100%;accent-color:var(--fa);margin:8px 0 0}
.fd-plate{display:flex;gap:12px;align-items:flex-start;padding:12px 0}.fd-plate+.fd-plate{border-top:1px solid #EFEFEC}
.fd-plate .fdx-av{width:38px;height:38px;border-radius:19px;color:#fff;font-weight:700;display:grid;place-items:center;flex:none}
.fd-plate .fdx-tx{flex:1;min-width:0}.fd-plate b{font-size:15.5px}.fd-plate small{display:block;font-size:13.5px;color:#3A3C42;margin-top:3px;line-height:1.4}
.fd-plate .fdx-md{display:inline-block;margin-left:6px;padding:3px 9px;border-radius:11px;background:#F2F2EF;font-size:11.5px;font-weight:600;vertical-align:2px}
.fd-mini{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}
.fd-mini div{background:#F2F2EF;border-radius:16px;padding:8px 10px;min-width:0}.fd-mini div.fdx-on{background:#111214;color:#fff}
.fd-mini small{display:block;font-size:11.5px;font-weight:600;opacity:.75}.fd-mini b{display:block;font-size:13px;line-height:1.25;overflow-wrap:anywhere}
.fd-soon{display:flex;gap:12px;align-items:center;background:#fff;border-radius:22px;padding:14px 16px;border:0;width:100%;text-align:left;font:inherit;color:inherit;cursor:pointer}
.fd-soon .fdx-ic{width:40px;height:40px;border-radius:20px;background:#F2F2EF;display:grid;place-items:center;flex:none}
.fd-soon .fdx-tx{flex:1;min-width:0}.fd-soon b{display:block;font-size:15.5px}.fd-soon small{display:block;font-size:13px;color:#5C5E66;line-height:1.35}
.fd-ord{display:flex;gap:6px;flex:none;width:86px}.fd-ord button{width:40px;height:40px;border-radius:20px;border:0;background:#F2F2EF;display:grid;place-items:center;cursor:pointer}.fd-ord button[disabled]{opacity:.3;cursor:default}
.fd-grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
/* the healthy view: dark, its own palette */
.fd-dk{--fa:#A6E06B;--fat:#2E4A23;background:#0E120E;color:#F2F5EF;border-radius:28px;padding:16px;display:flex;flex-direction:column;gap:12px}
.fd-dk .fd-c{background:#182017;color:#F2F5EF}
.fd-dk small,.fd-dk .fdx-mut{color:#A9B3A5}
.fd-dk .fd-h small{color:#A9B3A5}
.fd-dk .fd-row+.fd-row,.fd-dk .fd-sig+.fd-sig{border-color:#2A3428}
.fd-sig{display:flex;align-items:center;gap:10px;padding:10px 0}.fd-sig+.fd-sig{border-top:1px solid #2A3428}
.fd-sig .fdx-tx{flex:1;min-width:0}.fd-sig b{display:block;font-size:15px}.fd-sig small{display:block;font-size:12.5px}
.fd-pillg{padding:5px 11px;border-radius:14px;background:#2E4A23;color:#C6F09A;font-size:12.5px;font-weight:600;flex:none;max-width:52%;text-align:center;line-height:1.3}
.fd-goals{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.fd-goals button{border:0;background:none;padding:0;display:flex;flex-direction:column;align-items:center;gap:6px;font:inherit;color:#C8CEC4;cursor:pointer;min-width:0}
.fd-goals span{width:96px;max-width:100%;aspect-ratio:1;border-radius:50%;display:grid;place-items:center;font-size:13px;font-weight:700;line-height:1.15;text-align:center;padding:8px}
.fd-goals small{font-size:12.5px;text-align:center;line-height:1.3}
.fd-org{border:0;background:#182017;border-radius:22px;padding:12px;text-align:left;display:flex;flex-direction:column;gap:6px;font:inherit;color:#F2F5EF;cursor:pointer;min-width:0}
.fd-org .fdx-im{height:64px;display:grid;place-items:center}.fd-org img{max-height:60px;max-width:100%;width:auto}
.fd-org b{font-size:14.5px}.fd-org small{font-size:12.5px;line-height:1.35}.fd-org .fdx-lk{color:#C6F09A;font-weight:600}
.fd-fig{position:relative;border-radius:26px;background:linear-gradient(#FFFFFF,#E9EEF5);overflow:hidden}.fd-fig.fdx-dk{background:linear-gradient(#1E2A22,#121812)}
.fdf-im{position:absolute;left:0;top:10px;bottom:0;overflow:hidden}.fdf-im img{position:absolute;top:0;max-width:none;width:auto;pointer-events:none}
.fdf-pin{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.fdf-col{position:absolute;right:14px;top:18px;display:flex;flex-direction:column;gap:12px;font-size:12.5px;line-height:1.35;overflow-wrap:anywhere;min-width:0}
.fdf-col b{display:block;font-size:15px}.fdf-col small{display:block;color:#5C5E66}.fd-fig.fdx-dk .fdf-col small{color:#A9B3A5}.fdf-col small.fdf-ok{color:#C6F09A;font-weight:600;margin-top:4px}
.fdf-col .fdf-st b{font-size:20px;letter-spacing:-.02em}.fdf-col .fdf-st small{font-size:12px}.fdf-col .fdf-st.fdf-gl b{color:var(--fa)}
.fdf-col .fd-strk{padding:0;font-size:12.5px}
.fd-dk .fd-badge.fdx-g{background:#2E4A23;color:#C6F09A}.fd-dk .fd-badge.fdx-o{background:#2A3428;color:#C8CEC4}.fd-dk .fd-badge.fdx-e{background:#3D3520;color:#F6D58F}
.fd-dk .fd-btn.fdx-sec{background:#182017;color:#F2F5EF;box-shadow:inset 0 0 0 1px #2A3428}
.fd-dk .fd-btn{color:#10210A}
.fd-dk .fd-note{background:#1F291D;color:#E1E8DC}
.fd-2c,.fd-2c>div{display:flex;flex-direction:column;gap:12px;min-width:0}
@media (min-width:1180px){.fd-2c{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);align-items:start}}
`;
  document.head.appendChild(s);
}

/* ---------------------------------------------------------------- data */
const fdApi = (path, o) => API('/api/v2/food' + path, o);
function fdHour() { return new Date().getHours(); }
async function fdLoad(pid, force) {
  if (!pid || (FD.ld[pid] && !force)) return FD.ld[pid];
  FD.ld[pid] = (async () => {
    try { FD.d[pid] = await fdApi(`/${pid}/day?day=${today()}&hour=${fdHour()}`); FD.d[pid].at = Date.now(); }
    catch (e) { FD.d[pid] = { error: e.message || 'Could not load', status: e.status }; }
    FD.ld[pid] = null;
    fdQueueApply(pid);
    /* diet mode changed on another device: the tab bar follows straight away */
    if (typeof ME !== 'undefined' && ME && pid === ME.me) { let was = null; try { was = localStorage.getItem('uh-diet') } catch (_) {} const now = fdDietOn() ? '1' : '0'; if (was !== null && was !== now && document.body.classList.contains('rdy')) { if (now === '0' && S.tab === 'food' && P() && P().id === pid) { S.tab = 'summary'; S.sub = 0; try { history.replaceState(null, '', '/app/summary') } catch (_) {} } renderAll(); return; } }
    if (S.tab === 'food' && P() && P().id === pid) { renderSheet(); try { gbTop() } catch (_) {} }
    else if (S.tab === 'summary' && P() && P().id === pid) { const h = document.getElementById('fdhome'); if (h) h.outerHTML = foodHome(P()); }
  })();
  return FD.ld[pid];
}
function fdD(p) { const d = FD.d[p.id]; if (!d || (d.at && Date.now() - d.at > 5 * 60e3 && !FD.ld[p.id])) fdLoad(p.id, !!d); return d && !d.error ? d : (d && d.error ? d : null); }
function fdAcc(sum) { let o = ''; try { o = localStorage.getItem('uh-fdacc') || '' } catch (_) {} return o && /^#[0-9A-F]{6}$/i.test(o) ? o : FDACC[(sum && sum.mode) || 'eat'] || '#2F5BFF'; }
function fdTint(hex) { const n = parseInt(hex.slice(1), 16), r = n >> 16, g = (n >> 8) & 255, b = n & 255, m = x => Math.round(x + (255 - x) * .9); return `rgb(${m(r)},${m(g)},${m(b)})`; }
function fdStyle(sum) { const a = fdAcc(sum); return `--fa:${a};--fat:${fdTint(a)}`; }
function fdKcal(k) { if (!k) return ''; const a = Math.round(k[0]), b = Math.round(k[1]); return a === b ? a.toLocaleString('en-IN') : `${a.toLocaleString('en-IN')}–${b.toLocaleString('en-IN')}`; }
function fdMid(k) { return k ? Math.round((k[0] + k[1]) / 2) : 0; }
function fdT12(t) { if (!t) return ''; const [a, b] = t.split(':'); return `${(+a % 12) || 12}:${b} ${+a < 12 ? 'AM' : 'PM'}`; }
function fdIsSelf(p) { return !!(p && p.self); }
function fdSvcOn(k) { return !!(SVC && SVC[k] === true); }

/* offline: a meal saved while offline waits in this phone and is sent when the connection is back */
function fdQ() { try { return JSON.parse(localStorage.getItem('uh-fdq') || '[]') } catch (_) { return [] } }
function fdQset(q) { try { localStorage.setItem('uh-fdq', JSON.stringify(q.slice(-30))) } catch (_) {} }
function fdQueueApply(pid) { const d = FD.d[pid]; if (!d || d.error) return; const q = fdQ().filter(x => x.pid === pid && x.body.day === d.day); d.pending = q.map(x => ({ ...x.body, pending: true, items: x.body.items.map(i => ({ ...i, name: i.name || ((fdDish(i.id) || {}).name) || 'Food' })) })); }
async function fdFlush() { if (!navigator.onLine) return; const q = fdQ(); if (!q.length) return; const left = []; for (const x of q) { try { await fdApi(`/${x.pid}/meals`, { json: x.body }) } catch (e) { if (!navigator.onLine || e.status >= 500 || !e.status) left.push(x) } } fdQset(left); const pid = P() && P().id; if (pid) fdLoad(pid, true); if (q.length > left.length) toast((q.length - left.length) + ' saved meal' + (q.length - left.length > 1 ? 's' : '') + ' synced'); }
window.addEventListener('online', () => { fdFlush(); if (S && S.tab === 'food') renderSheet(); });
window.addEventListener('offline', () => { if (S && S.tab === 'food') renderSheet(); });

async function fdDishes() { if (FD.dishes) return FD.dishes; const p = P(); const r = await fdApi('/dishes' + (p && can(p, 'all') ? '?pid=' + p.id : '')); FD.dishes = r.dishes; FD.dishesFor = p && p.id; return FD.dishes; }
function fdDish(id) { return (FD.dishes || []).find(d => d.id === id); }

/* ---------------------------------------------------------------- pieces */
function fdRing(v, max, col, track, label, sub) {
  const C = 2 * Math.PI * 29, q = max > 0 ? Math.max(0, Math.min(1, v / max)) : 0;
  return `<div class="fd-ring"><svg width="72" height="72" viewBox="0 0 72 72" role="img" aria-label="${esc(label + ' ' + sub)}"><circle cx="36" cy="36" r="29" fill="none" stroke="${track}" stroke-width="9"/><circle cx="36" cy="36" r="29" fill="none" stroke="${col}" stroke-width="9" stroke-linecap="round" stroke-dasharray="${(C * q).toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 36 36)"/></svg><b>${label}</b><small>${sub}</small></div>`;
}
function fdBadge(fit) { const f = FDFIT[fit] || FDFIT.okay; return `<span class="fd-badge ${f[1]}">${f[0]}</span>`; }
function fdPartsCard(d, sum) {
  const parts = d.parts || {}, n = Object.values(parts).filter(Boolean).length, a = fdAcc(sum), C = 2 * Math.PI * 54;
  const segs = ['grain', 'protein', 'veg', 'fruit', 'dairy'];
  const arcs = segs.map((g, i) => `<circle cx="60" cy="60" r="54" fill="none" stroke="${parts[g] ? a : fdTint(a)}" stroke-width="12" stroke-dasharray="${(C / 5 - 3).toFixed(1)} ${C.toFixed(1)}" transform="rotate(${-90 + i * 72} 60 60)"/>`).join('');
  const nm = { grain: 'Grains & millets', protein: 'Dal, egg, fish or meat', veg: 'Vegetables', fruit: 'Fruit', dairy: 'Milk & curd' };
  return `<div class="fd-c fd-parts"><svg width="120" height="120" viewBox="0 0 120 120" role="img" aria-label="${n} of 5 plate parts today">${arcs}<text x="60" y="58" text-anchor="middle" font-size="24" font-weight="800" fill="#111214">${n}/5</text><text x="60" y="76" text-anchor="middle" font-size="11" fill="#5C5E66">plate parts</text></svg>
  <ul>${segs.map(g => `<li class="${parts[g] ? '' : 'fdx-no'}"><i></i>${nm[g]}${parts[g] ? '' : ' · to go'}</li>`).join('')}</ul></div>`;
}
function fdSkel() {
  return `<div class="fd" aria-busy="true" aria-label="Loading">
  <div class="fd-c" style="height:168px;display:grid;grid-template-columns:repeat(3,1fr);gap:10px;justify-items:center;align-items:center">${'<span class="fd-sk" style="width:72px;height:72px;border-radius:36px"></span>'.repeat(3)}</div>
  <div class="fd-c" style="display:flex;flex-direction:column;gap:18px">${[60, 50, 40].map(w => `<div style="display:flex;gap:12px;align-items:center"><span class="fd-sk" style="width:38px;height:38px;border-radius:19px"></span><span style="flex:1;display:flex;flex-direction:column;gap:7px"><i class="fd-sk" style="height:12px;width:${w}%"></i><i class="fd-sk" style="height:10px;width:${w + 25}%"></i></span></div>`).join('')}</div>
  <div class="fd-sk" style="height:96px;border-radius:24px"></div></div>`;
}

/* ---------------------------------------------------------------- the tab */
function foodPills(p) {
  const s = S.sub || 0, d = FD.d[p.id], sum = d && d.summary;
  const items = [['Today', '', !s, "S.sub=0;renderAll()"], ['For you', '', s === 'you', "S.sub='you';renderAll()"], ['Week', '', s === 'wk', "S.sub='wk';renderAll()"], ['Move', '', s === 'mv', "S.sub='mv';renderAll()"]];
  if (!(sum && (sum.pregnant || sum.kid))) items.push(['Body', '', s === 'bd', "S.sub='bd';renderAll()"]);
  return spills(items, 1);
}
function foodView(p) {
  fdCss();
  if (!p) return '';
  if (!can(p, 'all')) return lockCard(p);
  const d = fdD(p);
  if (!d) return foodPills(p) + fdSkel();
  if (d.error) return foodPills(p) + `<div class="fd"><div class="fd-c fd-empty"><span class="fdx-ei">${ic(FDI.warn, '#C4291C', 30)}</span><b>Couldn't load your food day</b><p>${esc(navigator.onLine ? d.error : 'You are offline. Meals you type or pick still save on this phone.')}</p><button class="fd-btn" onclick="fdLoad('${p.id}',true)">Try again</button></div></div>`;
  const sub = S.sub || 0, st = fdStyle(d.summary);
  let h = '';
  if (sub === 'you') h = fdYou(p, d);
  else if (sub === 'wk') h = fdWeek(p, d);
  else if (sub === 'mv') h = fdMove(p, d);
  else if (sub === 'bd' && !(d.summary.pregnant || d.summary.kid)) h = fdBody(p, d);
  else h = fdToday(p, d);
  return foodPills(p) + `<div class="fd" style="${st}">${h}</div>`;
}
function foodHead(p) {
  const d = p && FD.d[p.id], H = (a, b) => `<h2 class="gbt">${a} <br>${b}</h2>`, num = x => `<span class="gbp tx">${x}</span>`;
  if (!p || !can(p, 'all')) return '';
  if (!d || d.error) return H('Food &amp;', 'Move');
  const s = d.summary, sub = S.sub || 0;
  if (sub === 'you') return (s.signals || []).length ? H('Your plate, shaped', 'by your ' + num('reports')) : H('Meals that', 'fit ' + num('you'));
  if (sub === 'wk') return s.route.who === 'doctor' ? H('Your plan comes', 'from ' + num('your doctor')) : H('Ideas for', 'the ' + num('week'));
  if (sub === 'mv') return H(num(d.weekMin) + ' of 150', 'minutes this week');
  if (sub === 'bd' && s.bmi) return H('Your BMI is', num(s.bmi) + ' today');
  if (!s.profile && !s.pregnant && !s.kid) return H('Plan your plate', 'in four taps <span class="gbp" aria-hidden="true">' + GBI.add + '</span>');
  if (s.targets.plate) { const n = Object.values(d.parts || {}).filter(Boolean).length; return H(num(n) + ' of 5', 'plate parts today'); }
  if (s.targets.kcal && d.left != null) return d.left >= 0 ? H(num(d.left.toLocaleString('en-IN')) + ' kcal', 'left today') : H(num(Math.abs(d.left).toLocaleString('en-IN')) + ' kcal', 'over today');
  const n = d.meals.length; return H(num(n) + ' meal' + (n === 1 ? '' : 's'), 'logged today');
}

/* Today: rings or plate, nudge, one timeline of meals and medicines, an idea, the family kitchen, the streak */
function fdToday(p, d) {
  const s = d.summary, w = writer(p), pend = d.pending || [];
  if (!s.profile && !s.pregnant && !s.kid) {
    return `<div class="fd-c fd-empty"><span class="fdx-ei">${ic(FDI.fork, 'var(--fa)', 32)}</span><b>Set up Food &amp; Move</b><p>Pick a goal, your food style and how active you are. Your plate, ideas and reminders follow from that.</p>${w ? `<button class="fd-btn" onclick="openFoodSetup('${p.id}')">Start · 4 taps</button>` : ''}</div>` + fdTodayList(p, d, pend) + fdMoreRows(p, d);
  }
  let top = '';
  if (s.targets.plate) top = fdPartsCard(d, s);
  else if (s.targets.kcal) top = `<div class="fd-c fd-rings">${fdRing(fdMid(d.kcal), s.targets.kcal, 'var(--fa)', 'var(--fat)', fdMid(d.kcal).toLocaleString('en-IN'), 'of ' + s.targets.kcal.toLocaleString('en-IN') + ' kcal')}${fdRing(d.protein, s.targets.protein || 1, '#2F5BFF', '#EAF0FF', Math.round(d.protein) + ' g', 'of ' + (s.targets.protein || '–') + ' g protein')}${fdRing(d.moved, 30, '#C2410C', '#FCEBDD', d.moved + ' min', 'of 30 moved')}</div>`;
  else top = `<div class="fd-note">${ic(FDI.spark, 'var(--fa)', 18)}<span>Add your height and weight in your health profile to see your daily target. <a href="#" onclick="openProfile();return false" style="font-weight:600">Add them</a></span></div>`;
  const nudge = d.nudge ? `<div class="fd-note">${ic(FDI.spark, 'var(--fa)', 18)}<span>${esc(d.nudge)}</span></div>` : '';
  const off = !navigator.onLine ? `<div class="fd-off">${ic(FDI.off, '#F2B84B', 18)}<span>You're offline. ${pend.length ? pend.length + ' meal' + (pend.length > 1 ? 's are' : ' is') + ' saved on this phone and will sync when you\'re back.' : 'Meals you type or pick still save on this phone.'}</span></div>` : '';
  const doc = s.route.who === 'doctor' ? `<button class="fd-soon" onclick="S.sub='you';renderAll()"><span class="fdx-ic">${ic(FDI.warn, '#A33A63', 20)}</span><span class="fdx-tx"><b>Your sugar plan comes from your doctor</b><small>${esc(s.route.why)}</small></span>${ic(FDI.chev, '#B4B6BC', 16)}</button>` : '';
  const act = w ? `<div class="fd-grid2 fd-act"><button class="fd-btn" onclick="fdPhoto('${d.nextSlot}',true)">${ic(FDI.cam, '#fff', 19)}Snap a meal</button><button class="fd-btn fdx-sec" onclick="openFoodAdd('${d.nextSlot}')">Type or pick</button></div>` : '';
  return off + top + act + nudge + doc + `<div class="fd-2c"><div>${fdTodayList(p, d, pend)}</div><div>${fdIdea(p, d)}${fdFamCard(p)}${fdStreak(d)}</div></div>` + fdMoreRows(p, d);
}
function fdTodayList(p, d, pend) {
  const w = writer(p), rows = [];
  const meals = [...d.meals, ...pend];
  FDSLOTS.forEach(sl => {
    const ms = meals.filter(m => m.slot === sl);
    ms.forEach(m => {
      const k = m.items.reduce((a, i) => [a[0] + (i.kcal ? i.kcal[0] : 0), a[1] + (i.kcal ? i.kcal[1] : 0)], [0, 0]);
      const nm = m.items.map(i => (i.qty && i.qty !== 1 ? (i.qty === .5 ? '½ ' : i.qty + ' × ') : '') + i.name).join(', ');
      rows.push({ t: m.time || ({ breakfast: '08:00', lunch: '13:00', snack: '17:00', dinner: '20:30' })[sl], h: `<button class="fd-row" ${m.pending ? '' : `onclick="openFoodMeal('${m.id}')"`}><span class="fdx-ic ${m.pending ? 'fdx-wt' : 'fdx-dn'}">${ic(m.pending ? FDI.clock : FDI.tick, m.pending ? '#8A4B00' : '#1A7F37', 17)}</span><span class="fdx-tx"><b>${FDSLOTN[sl]}${m.time ? ' · ' + fdT12(m.time) : ''}${m.source === 'photo' ? ' · photo' : m.source === 'voice' ? ' · voice' : ''}</b><small>${esc(nm)}${m.pending ? ' · saved here, waiting to sync' : ''}</small></span>${d.summary.kid || !fdMid(k) ? '' : `<span class="fdx-en">${fdMid(k)}</span>`}</button>` });
    });
    if (!ms.length) {
      const idea = sl === d.nextSlot && d.ideas[0];
      rows.push({ t: ({ breakfast: '08:00', lunch: '13:00', snack: '17:00', dinner: '20:30' })[sl], h: `<div class="fd-row"><span class="fdx-ic fdx-em"></span><span class="fdx-tx"><b>${FDSLOTN[sl]}</b><small>${idea ? esc(idea.name) + (idea.protein >= 7 ? ` · ${idea.protein} g protein` : '') : 'Not logged yet'}</small></span>${w ? `<button class="fd-add" onclick="openFoodAdd('${sl}')" aria-label="Add ${FDSLOTN[sl]}">Add</button>` : ''}</div>` });
    }
  });
  /* medicines on the same timeline (board 18): times as on the prescription */
  try {
    if (can(p, 'all')) dosePlan(p.id).forEach(x => rows.push({ t: x.t, h: `<div class="fd-row"><span class="fdx-ic fdx-md">${ic(FDI.pill, '#2F5BFF', 17)}</span><span class="fdx-tx"><b>${esc(x.m.name)}</b><small>${fdT12(x.t)}${x.m.note ? ' · ' + esc(x.m.note) : ''} · as prescribed</small></span><span class="fdx-en" style="color:${x.done ? '#1A7F37' : '#5C5E66'}">${x.done ? (x.done.skipped ? 'Skipped' : 'Taken') : ''}</span></div>` }));
  } catch (_) {}
  rows.sort((a, b) => a.t.localeCompare(b.t));
  return `<div class="fd-c fd-tl">${rows.map(r => r.h).join('')}</div>`;
}
function fdIdea(p, d) {
  const x = d.ideas[0]; if (!x) return '';
  return `<button class="fd-idea" onclick="openDish('${x.id}')"><span class="fdx-th" aria-hidden="true">${ic(FDI.fork, '#F5C28A', 30)}</span><span class="fdx-tx"><small class="fdx-k">${esc(FDSLOTN[d.nextSlot].toUpperCase())} IDEA · TAMIL NADU</small><b>${esc(x.name)}</b><small class="fdx-s">${x.kcal ? fdKcal(x.kcal) + ' kcal · ' : ''}${x.protein} g protein${x.why && x.why[0] ? ' · ' + esc(x.why[0].t.toLowerCase()) : ''}</small></span><span class="fdx-go">${ic(FDI.chev, '#111214', 18)}</span></button>`;
}
function fdStreak(d) {
  const s = d.streak || { days: 0, freezesLeft: 2 };
  if (!s.days) return `<div class="fd-strk">${ic(FDI.flame, '#C2410C', 18)}<span>Log a meal today to start a streak. A missed day never resets it.</span></div>`;
  return `<div class="fd-strk">${ic(FDI.flame, '#C2410C', 18)}<span><b>${s.days}-day streak</b> · ${s.freezesLeft} free day${s.freezesLeft === 1 ? '' : 's'} left this month</span></div>`;
}
function fdFamCard(p) {
  if (!fdIsSelf(p)) return '';
  const fam = (ME.people || []).filter(q => can(q, 'all'));
  if (fam.length < 2) return '';
  return `<button class="fd-soon" onclick="openFamilyKitchen()"><span class="fdx-ic">${ic(FDI.people, '#2F5BFF', 20)}</span><span class="fdx-tx"><b>Tonight, one dinner for ${fam.length}</b><small>Cook once; each plate fits that person</small></span>${ic(FDI.chev, '#B4B6BC', 16)}</button>`;
}
function fdMoreRows(p, d) {
  if (!fdIsSelf(p)) return '';
  return `<div class="fd-grid2"><button class="fd-soon" onclick="openTiffin()"><span class="fdx-ic">${ic(FDI.bag, '#5C5E66', 19)}</span><span class="fdx-tx"><b>Healthy tiffin</b><small>${fdSvcOn('tiffin') ? 'Home cooks near you' : 'Coming soon'}</small></span></button><button class="fd-soon" onclick="openFoodWhatsApp()"><span class="fdx-ic">${ic(FDI.chat, '#5C5E66', 19)}</span><span class="fdx-tx"><b>Log on WhatsApp</b><small>Coming soon</small></span></button></div>`;
}

/* For you (the healthy view): what the lab marked, on the body and as organ tiles, goals, and who makes the plan */
function fdYou(p, d) {
  const s = d.summary, sig = s.signals || [], pg = s.pregnant;
  if (s.route.who === 'doctor') return fdDoctorGuided(p, d);
  const rows = sig.map(x => `<div class="fd-sig"><span class="fdx-tx"><b>${esc(x.test)} ${esc(x.value)}${x.unit ? ' ' + esc(x.unit) : ''}</b><small>Lab marked ${esc(x.flag)}${x.day ? ' · ' + esc(dShort(x.day)) : ''}</small></span><span class="fd-pillg">${esc(x.focus)}</span></div>`).join('');
  const sigCard = sig.length ? `<div class="fd-c"><div class="fd-h"><b>From your reports</b><small>only what the lab marked</small></div>${rows}${s.route.who === 'dietitian' ? `<p class="fdx-mut" style="margin:8px 0 0;font-size:13px;line-height:1.4">${esc(s.route.why)}</p>` : ''}</div>`
    : `<div class="fd-c"><b style="font-size:15.5px">No food-related marks in your reports</b><p class="fdx-mut" style="margin:6px 0 0;font-size:13.5px;line-height:1.45">When a lab marks sugar, cholesterol, haemoglobin, vitamin D, B12, uric acid or kidney values, the dishes here follow it.</p>${writer(p) ? `<button class="fd-btn fdx-sec" style="margin-top:12px;height:44px" onclick="pickReport()">Add a report</button>` : ''}</div>`;
  const keys = sig.map(x => x.key);
  let body = '';
  if (keys.includes('lipids') && FDFIG[s.sex]) {
    const L = sig.find(x => x.key === 'lipids');
    body = fdFig(s.sex, 290, `<b>Heart</b><small>${esc(L.test)} ${esc(L.value)}${L.unit ? ' ' + esc(L.unit) : ''}</small><small>Lab marked high</small><small class="fdf-ok">${esc(L.focus)}</small>`, { pin: 'heart', dark: 1, alt: 'Your 3D body with the heart marked' });
  }
  const tiles = sig.filter(x => ORG_IMG[x.key]).slice(0, 4).map(x => { const o = ORG_IMG[x.key]; return `<button class="fd-org" onclick="openFoodGoal('${x.key === 'lipids' ? 'lowoil' : x.key === 'sugar' ? 'sugar' : 'all'}')"><span class="fdx-im"><img src="${o[0]}" alt="${o[1]}" loading="lazy"></span><b>${o[1]} · ${o[2]}</b><small>${esc(x.test)} ${esc(x.value)} · lab marked ${esc(x.flag)}</small><small class="fdx-lk">${esc(x.focus)} ›</small></button>`; }).join('');
  const goals = `<div class="fd-sect" style="color:#A9B3A5">Find meals by goal</div><div class="fd-goals">
   <button onclick="openFoodGoal('sugar')"><span style="background:radial-gradient(circle,#2E4A23 0 46%,#3B3226 47%);color:#C6F09A">Steady<br>sugar</span><small>Dal with every carb</small></button>
   <button onclick="openFoodGoal('protein')"><span style="background:radial-gradient(circle,#4A3A1F 0 46%,#3B3226 47%);color:#F6D58F">12 g+<br>protein</span><small>From real food</small></button>
   <button onclick="openFoodGoal('lowoil')"><span style="background:radial-gradient(circle,#1F3A45 0 46%,#3B3226 47%);color:#A8DDEF">Low<br>oil</span><small>Steamed, grilled</small></button></div>`;
  const wk = d.week || {};
  const pat = wk.logged ? `<div class="fd-c"><div class="fd-h"><b>Last 7 days, from your log</b><small>${wk.logged} day${wk.logged > 1 ? 's' : ''} logged</small></div><div class="fd-dl" style="grid-template-columns:repeat(3,minmax(0,1fr))"><div><b style="color:#C6F09A">${wk.dalDays}</b><small>days with dal</small></div><div><b style="color:#F6D58F">${wk.sweetDays}</b><small>days with sweets</small></div><div><b style="color:${wk.fried ? '#F6D58F' : '#C6F09A'}">${wk.fried}</b><small>fried items</small></div></div><p class="fdx-mut" style="margin:10px 0 0;font-size:12.5px;line-height:1.4">Shown beside your reports so you can see your own pattern. The app does not say one caused the other.</p></div>` : '';
  const plan = `<button class="fd-c" style="border:0;width:100%;text-align:left;font:inherit;color:inherit;display:flex;gap:12px;align-items:center;cursor:pointer;background:#1F291D" onclick="S.sub='wk';renderAll()"><span style="width:40px;height:40px;border-radius:20px;background:#A6E06B;display:grid;place-items:center;flex:none">${ic(FDI.cal, '#10210A', 18)}</span><span style="flex:1;min-width:0"><b style="display:block;font-size:15.5px">${s.route.who === 'dietitian' ? 'Your full plan: from a registered dietitian' : 'Ideas for the week'}</b><small style="display:block;font-size:13px">${s.route.who === 'dietitian' ? (fdSvcOn('dietitian') ? 'Book one in the app' : 'Dietitians join soon · ideas meanwhile') : 'Breakfast to dinner, from dishes that fit you'}</small></span>${ic(FDI.chev, '#A9B3A5', 16)}</button>`;
  return `<div class="fd-dk">${sigCard}${body}${tiles ? `<div class="fd-grid2">${tiles}</div>` : ''}${goals}${pat}${plan}<p class="fdx-mut" style="margin:0 4px;font-size:11.5px;line-height:1.45">Based on your lab's own marks and our standard recipes. Not medical advice; your doctor${s.route.who === 'dietitian' ? ' and dietitian' : ''} decide${s.route.who === 'dietitian' ? '' : 's'} any treatment.</p></div>`;
}
function fdDoctorGuided(p, d) {
  const s = d.summary, g = (s.signals || []).find(x => x.key === 'sugar') || {};
  const doc = (preg(p) || {}).doctor || '';
  return `<div class="fd-c"><div style="display:flex;align-items:center;gap:12px"><span style="flex:1;min-width:0"><small style="display:block;font-size:12.5px;color:#5C5E66">${esc(g.test || 'Sugar test')}${g.day ? ' · ' + esc(dShort(g.day)) : ''}</small><b style="font-size:20px">${esc(g.value || '')}${g.unit ? ' ' + esc(g.unit) : ''}</b></span><span class="fd-badge fdx-e">Lab marked high</span></div><p style="margin:8px 0 0;font-size:13.5px;color:#3A3C42;line-height:1.45">Labs print adult ranges. In pregnancy, your doctor reads this result and decides any food changes.</p></div>
  <div class="fd-c fd-tl"><div class="fd-sect" style="margin:10px 0 2px">What the app does now</div>
  <div class="fd-row"><span class="fdx-ic" style="background:var(--fat)">${ic(FDI.cam, 'var(--fa)', 17)}</span><span class="fdx-tx"><b style="font-weight:500;font-size:14.5px">Keeps logging your plates, with no targets</b></span></div>
  <div class="fd-row"><span class="fdx-ic" style="background:var(--fat)">${ic('<path d="M12 15V4M8 8l4-4 4 4M5 14v5h14v-5"/>', 'var(--fa)', 17)}</span><span class="fdx-tx"><b style="font-weight:500;font-size:14.5px">Sends this week's meals to your doctor in one tap</b></span></div>
  <div class="fd-row"><span class="fdx-ic" style="background:var(--fat)">${ic(FDI.warn, 'var(--fa)', 17)}</span><span class="fdx-tx"><b style="font-weight:500;font-size:14.5px">Gently notes sweets and juices when you log them</b></span></div></div>
  <div class="fd-c" style="background:var(--fat)"><b style="display:block;font-size:15px;margin-bottom:8px">Ask at your next visit</b><div class="fd-chips"><span class="fd-chip" style="height:auto;padding:8px 12px;font-size:13.5px;cursor:default">How much rice per meal?</span><span class="fd-chip" style="height:auto;padding:8px 12px;font-size:13.5px;cursor:default">Which fruits are fine?</span><span class="fd-chip" style="height:auto;padding:8px 12px;font-size:13.5px;cursor:default">Should I see a dietitian?</span></div></div>
  <button class="fd-btn fdx-w" onclick="fdShareWeek('${p.id}')">Share this week's meals${doc ? ' with ' + esc(doc) : ''}</button>
  <button class="fd-btn fdx-sec fdx-w" onclick="openTiffin('dietitian')">Book a dietitian</button>`;
}

/* Week: seven days of ideas from dishes that fit; a swap per meal; who makes the full plan */
let FDW = { day: 0, swap: {} };
function fdWeek(p, d) {
  const s = d.summary, wk = FD.w[p.id];
  if (s.route.who === 'doctor') return fdDoctorGuided(p, d);
  if (!wk) { if (!FD.w['ld' + p.id]) { FD.w['ld' + p.id] = 1; fdApi(`/${p.id}/week?start=${today()}`).then(r => { FD.w[p.id] = r; FD.w['ld' + p.id] = 0; if (S.tab === 'food' && S.sub === 'wk') renderSheet(); }).catch(e => { FD.w['ld' + p.id] = 0; toast(e.message) }); } return `<div class="fd-sk" style="height:54px;border-radius:18px"></div><div class="fd-sk" style="height:300px;border-radius:24px"></div>`; }
  const di = Math.min(FDW.day, 6), day = wk.days[di];
  const days = wk.days.map((x, i) => { const dt = new Date(x.day + 'T00:00'); return `<button class="${i === di ? 'fdx-on' : ''}" aria-pressed="${i === di}" onclick="FDW.day=${i};renderSheet()"><small>${dt.toLocaleDateString(LOC(), { weekday: 'short' })}</small><b>${dt.getDate()}</b></button>`; }).join('');
  const banner = s.route.who === 'dietitian' ? `<div class="fd-note">${ic(FDI.spark, 'var(--fa)', 18)}<span>${esc(s.route.why)} ${fdSvcOn('dietitian') ? '' : 'Dietitians join Urban Health soon; these ideas fit your reports meanwhile.'}</span></div>` : '';
  const rows = FDSLOTS.map(sl => { const x = day.meals[sl]; if (!x) return ''; return `<div class="fd-row"><span style="width:74px;flex:none;font-size:12.5px;font-weight:600;color:#5C5E66">${FDSLOTN[sl]}</span><button class="fdx-tx" style="border:0;background:none;text-align:left;font:inherit;color:inherit;padding:0;cursor:pointer" onclick="openDish('${x.id}')"><b>${esc(x.name)}</b><small>${esc(x.serving)}${x.kcal ? ' · ' + fdKcal(x.kcal) + ' kcal' : ''}</small></button>${fdBadge(x.fit)}</div>`; }).join('');
  return banner + `<div class="fd-wk">${days}</div><div class="fd-c fd-tl">${rows}</div>
  <div class="fd-grid2"><button class="fd-btn fdx-sec" onclick="fdSwapDay('${p.id}')">Swap this day</button><button class="fd-btn fdx-sec" onclick="openFoodGrocery('${p.id}')">Grocery list</button></div>
  <p style="margin:0 4px;font-size:12.5px;color:#5C5E66;line-height:1.45">Ideas from our Tamil Nadu dish library, matched to your goal, food style and reports. Values are approximate per home serving.</p>`;
}
async function fdSwapDay(pid) { const wk = FD.w[pid]; if (!wk) return; const d = wk.days[FDW.day]; try { const next = await fdApi(`/dishes?pid=${pid}`); const used = new Set(Object.values(d.meals).filter(Boolean).map(x => x.id)); FDSLOTS.forEach(sl => { const pick = next.dishes.filter(x => x.slots.includes(sl) && x.fit === 'good' && !used.has(x.id) && x.groups.length); if (pick.length) { const k = Math.floor(Math.random() * pick.length); d.meals[sl] = pick[k]; used.add(pick[k].id); } }); renderSheet(); hap(10); } catch (e) { toast(e.message) } }
function openFoodGrocery(pid) {
  const wk = FD.w[pid]; if (!wk) return;
  const want = {}; wk.days.forEach(d => FDSLOTS.forEach(sl => { const x = d.meals[sl]; if (x) want[x.id] = (want[x.id] || 0) + 1; }));
  fdDishes().then(() => Promise.all(Object.keys(want).map(id => fdApi('/dishes/' + id)))).then(ds => {
    const items = {}; ds.forEach(x => (x.ingredients || []).forEach(i => { const k = i.split(' · ')[0].trim(); items[k] = (items[k] || 0) + want[x.id]; }));
    const list = Object.keys(items).sort();
    page('Grocery list', `<div class="fd" style="${fdStyle(FD.d[pid] && FD.d[pid].summary)}"><div class="fd-c fd-tl">${list.map(k => `<label class="fd-row" style="cursor:pointer"><input type="checkbox" style="width:22px;height:22px;accent-color:var(--fa);flex:none"><span class="fdx-tx"><b style="font-weight:500">${esc(k)}</b><small>for ${items[k]} meal${items[k] > 1 ? 's' : ''} this week</small></span></label>`).join('') || '<p>No ingredients yet.</p>'}</div><p style="margin:0 4px;font-size:12.5px;color:#5C5E66">Ordering groceries from a partner store comes later.</p></div>`, 'FOOD');
  }).catch(e => toast(e.message));
}

/* Move: the week's minutes, today's set for the mode, short ones */
const FDRTN = {
  circuit: { t: 'Home circuit', d: '15 min · no equipment', c: '#1A7F37', bg: '#E3F5E8', m: [['March in place', 'Lift your knees and swing your arms. Keep a pace you can talk at.', 180, 'stand'], ['Chair squats', 'Stand in front of a chair. Sit back until you touch it, then stand. 12 times.', 90, 'stand'], ['Wall push-ups', 'Hands on a wall at shoulder height. Bend your elbows, then push back. 10 times.', 75, 'stand'], ['Lunges', 'Step forward and bend both knees. Push back. 8 each leg; hold a chair if needed.', 120, 'stand'], ['Plank', 'Forearms and knees (or toes) on the floor, body straight. Hold, breathing slowly.', 40, 'four'], ['March in place', 'Easy pace to finish. Breathe out slowly.', 120, 'stand']] },
  strength: { t: 'Strength at home', d: '18 min · slowly harder each week', c: '#C2410C', bg: '#FCEBDD', m: [['Warm-up march', 'March in place and roll your shoulders.', 120, 'stand'], ['Squats', 'Feet shoulder-width apart. Sit back and down, then stand. 15 times, slowly.', 120, 'stand'], ['Push-ups', 'From the wall, a table edge or the floor. Pick the one you can do 10 times well.', 120, 'four'], ['Lunges', '10 each leg. Keep your front knee over your ankle.', 150, 'stand'], ['Chair dips', 'Hands on a steady chair behind you. Bend your elbows, then push up. 10 times.', 90, 'sit'], ['Plank', 'Hold 30 seconds, rest, hold again.', 90, 'four'], ['Stretch', 'Reach up, then gently fold forward. Breathe.', 90, 'stand']] },
  wake: { t: 'Morning wake-up', d: '5 min · everyone', c: '#2F5BFF', bg: '#EEF2FF', m: [['Tall reach', 'Reach both arms up, rise on your toes, then lower.', 40, 'stand'], ['Shoulder rolls', 'Roll your shoulders back ten times, then forward.', 40, 'stand'], ['Side bends', 'One arm overhead, lean gently to the side. Swap.', 50, 'stand'], ['March in place', 'Lift your knees and swing your arms.', 90, 'stand'], ['Slow breathing', 'In through your nose for 4, out for 6.', 60, 'sit']] },
  balance: { t: 'Strength and balance', d: '10 min · 65 and over', c: '#5E5CE6', bg: '#EEEEFE', m: [['Sit to stand', 'From a firm chair, stand up without your hands if you can. 8 times.', 120, 'sit'], ['Heel raises', 'Hold the chair back. Rise onto your toes, then lower. 10 times.', 90, 'stand'], ['One-leg stand', 'Hold the chair. Lift one foot for 10 seconds. Swap.', 120, 'stand'], ['Wall push-ups', 'Hands on the wall. Bend and push back. 8 times.', 90, 'stand'], ['Ankle circles', 'Sitting, circle each ankle slowly.', 60, 'sit']], n: 'Keep a chair or wall within reach for every move.' }
};
function fdRtnFor(s) { const m = s.mode; if (s.pregnant) return 'preg'; if (m === 'mother') return 'post'; if (m === 'gain' || m === 'gainw') return 'strength'; if (m === 'strength') return 'balance'; return 'circuit'; }
function fdMove(p, d) {
  try { Object.assign(RTN, FDRTN) } catch (_) {}
  const s = d.summary, k = s.kid ? null : fdRtnFor(s), r = k && RTN[k];
  const t0 = new Date(today() + 'T00:00'), mon = new Date(t0); mon.setDate(t0.getDate() - ((t0.getDay() + 6) % 7));
  const mins = [0, 0, 0, 0, 0, 0, 0], str = new Set();
  (REC[p.id] || []).filter(x => x.kind === 'activity').forEach(x => { const dd = new Date((x.day || '') + 'T00:00'), i = Math.round((dd - mon) / 864e5); if (i >= 0 && i < 7) { mins[i] += +x.min || 0; if (x.strength) str.add(i); } });
  const mx = Math.max(30, ...mins), ti = (t0.getDay() + 6) % 7;
  const bars = `<div class="fd-c"><div class="fd-h"><b>This week</b><small>${str.size} of 2 strength days</small></div>${mins.some(Boolean) ? '' : '<p style="margin:0 0 10px;font-size:13.5px;color:#5C5E66">Each session you finish here adds its minutes.</p>'}<div class="fd-bars"${mins.some(Boolean) ? '' : ' style="height:12px"'}>${mins.map(v => `<i class="${v ? '' : 'fdx-z'}" style="height:${v ? Math.max(8, Math.round(v / mx * 84)) : 6}px"></i>`).join('')}</div><div class="fd-bard">${['M', 'T', 'W', 'T', 'F', 'S', 'S'].map((x, i) => `<span class="${i === ti ? 'fdx-t' : ''}">${x}</span>`).join('')}</div></div>`;
  const plan = r ? `<div class="fd-c" style="background:#111214;color:#fff"><div style="display:flex;align-items:center;gap:12px"><span style="flex:1;min-width:0"><small style="display:block;font-size:12.5px;color:#A3A6AE;font-weight:600;letter-spacing:.04em">TODAY'S PLAN</small><b style="font-size:19px">${esc(r.t)}</b><small style="display:block;font-size:13px;color:#C9CBD1;margin-top:2px">${esc(r.d)}</small></span>${writer(p) ? `<button class="fd-btn" style="background:#fff;color:#111214;height:46px" onclick="fdStartMove('${p.id}','${k}')">Start</button>` : ''}</div></div>
  <div class="fd-c fd-tl">${r.m.map((m, i) => `<div class="fd-mv"><i>${i + 1}</i><b>${esc(m[0])}</b><span>${m[2] >= 60 ? Math.round(m[2] / 60) + ' min' : m[2] + ' s'}</span></div>`).join('')}</div>` : `<div class="fd-c"><b style="font-size:16px">Family play</b><p style="margin:6px 0 12px;font-size:14px;color:#5C5E66">Frog jumps, star jumps and a bear walk, with a parent. Five minutes.</p></div>`;
  const short = ['wake', 'desk', 'bed', 'breathe'].filter(x => RTN[x]).map(x => `<button class="fd-chip" onclick="fdStartMove('${p.id}','${x}')">${esc(RTN[x].t)} · ${esc(String(RTN[x].d).split(' · ')[0])}</button>`).join('');
  return bars + plan + `<div class="fd-sect">Short ones</div><div class="fd-chips">${short}</div><p style="margin:0 4px;font-size:13px;color:#5C5E66;line-height:1.45">WHO advises 150 minutes of moderate activity a week and strength work on 2 days. Stop if anything hurts; ask your doctor if you have a heart condition.</p>`;
}
function fdStartMove(pid, k) { try { Object.assign(RTN, FDRTN) } catch (_) {} fdRtWrap(); FD.mv = { pid, k, t0: Date.now() }; openRoutine(k); }
/* when a routine started from Move finishes, its minutes are saved */
function fdRtWrap() {
  if (typeof window.rtNext !== 'function' || window.rtNext.__fd) return;
  const orig = window.rtNext; const w = function () { const mv = FD.mv; const r = mv && RT && RTN[RT.k]; const last = r && RT.i >= r.m.length - 1; const res = orig.apply(this, arguments); if (mv && last) { FD.mv = null; const min = Math.max(1, Math.round(r.m.reduce((a, m) => a + m[2], 0) / 60)); fdApi(`/${mv.pid}/move`, { json: { minutes: min, routine: r.t, strength: mv.k === 'strength' || mv.k === 'balance' || mv.k === 'circuit' } }).then(() => { loadRecords(mv.pid).then(() => { fdLoad(mv.pid, true); }); }).catch(() => {}); } return res; }; w.__fd = 1; window.rtNext = w;
}

/* The person's 3D body, cropped to the torso, with its words in a column beside it: nothing is ever drawn over the model.
   pin: an organ point measured on the render (heart: male 330,460 of 617×760 · female 382,322 of 720×693) */
const FDFIG = { male: { src: '/a/gb-body-m.e8ae39fa.webp', w: 617, h: 760, x0: 60, x1: 560, heart: [330, 460] }, female: { src: '/a/gb-body-f.37d36c69.webp', w: 720, h: 693, x0: 200, x1: 520, heart: [382, 322] } };
function fdFig(sex, H, col, opt) {
  const c = FDFIG[sex]; if (!c) return '';
  opt = opt || {}; const sc = H / c.h, vis = Math.round((c.x1 - c.x0) * sc);
  let pin = '';
  if (opt.pin) { const px = Math.round((c[opt.pin][0] - c.x0) * sc), py = Math.round(c[opt.pin][1] * sc) + 10; pin = `<svg aria-hidden="true" class="fdf-pin"><line x1="${px}" y1="${py}" x2="${vis + 10}" y2="${py}" stroke="${opt.pc || '#A6E06B'}" stroke-width="1.5"/><circle cx="${px}" cy="${py}" r="6" fill="${opt.pc || '#A6E06B'}" stroke="${opt.ring || '#0E120E'}" stroke-width="2"/></svg>`; opt.top = Math.max(12, py - 22); }
  return `<div class="fd-fig ${opt.dark ? 'fdx-dk' : ''}" style="height:${H + 20}px"><div class="fdf-im" style="width:${vis}px"><img src="${c.src}" alt="${esc(opt.alt || 'Your 3D body')}" width="${Math.round(c.w * sc)}" height="${H}" style="left:${-Math.round(c.x0 * sc)}px;height:${H}px" loading="lazy"></div>${pin}<div class="fdf-col" style="left:${vis + 14}px${opt.top != null ? ';top:' + opt.top + 'px' : ''}">${col}</div></div>`;
}
/* Body: BMI with Indian cut-offs, resting and daily need, the person's own 3D body, a goal and its date */
function fdBody(p, d) {
  const s = d.summary;
  if (!s.bmi) return `<div class="fd-c fd-empty"><span class="fdx-ei">${ic(FDI.body, 'var(--fa)', 30)}</span><b>Add your height and weight</b><p>We work out your BMI with the Indian cut-offs and your daily energy need from them.</p>${writer(p) ? `<button class="fd-btn" onclick="openProfile()">Add them</button>` : ''}</div>`;
  const goal = (s.profile && s.profile.goal) || null, t = s.targets;
  const pos = Math.max(0, Math.min(100, (s.bmi - 14) / (32 - 14) * 100));
  const band = s.bmi < 18.5 ? 'below the healthy range' : s.bmi < 23 ? 'in the healthy range' : s.bmi < 25 ? 'above the healthy range for Indians' : 'well above the healthy range for Indians';
  let when = '';
  if (goal && s.weight && t.mode === 'lose' && goal < s.weight) { const wks = Math.ceil((s.weight - goal) / 0.5), dt = new Date(); dt.setDate(dt.getDate() + wks * 7); when = `At about 0.5 kg a week you would reach ${goal} kg around <b>${dt.toLocaleDateString(LOC(), { day: 'numeric', month: 'short', year: 'numeric' })}</b>.`; }
  else if (goal && s.weight && (t.mode === 'gain' || t.mode === 'gainw') && goal > s.weight) { const wks = Math.ceil((goal - s.weight) / 0.25), dt = new Date(); dt.setDate(dt.getDate() + wks * 7); when = `At about 0.25 kg a week you would reach ${goal} kg around <b>${dt.toLocaleDateString(LOC(), { day: 'numeric', month: 'short', year: 'numeric' })}</b>.`; }
  const canGoal = writer(p) && ['lose', 'gain', 'gainw'].includes(t.mode);
  const hMin = s.height ? Math.ceil(18.5 * (s.height / 100) ** 2) : 40;
  const gv = goal || (t.mode === 'lose' ? Math.max(hMin, Math.round(s.weight - 5)) : Math.round(s.weight + 3));
  const col = `<span class="fdf-st"><small>Now</small><b>${s.weight} kg</b></span>${goal ? `<span class="fdf-st fdf-gl"><small>Goal</small><b>${goal} kg</b></span>` : ''}<span class="fdf-st"><small>BMI</small><b>${s.bmi}</b></span><span class="fdf-st"><small>Height</small><b>${s.height} cm</b></span>`;
  return `<div class="fd-2c"><div>${FDFIG[s.sex] ? fdFig(s.sex, 300, col, { alt: (firstName(p) || 'Your') + ' 3D body' }) : ''}</div><div>
  ${canGoal ? `<div class="fd-c"><label for="fdgoal" style="display:flex;justify-content:space-between;font-size:14.5px;font-weight:600"><span>Goal weight</span><span id="fdgv">${gv} kg</span></label><input id="fdgoal" class="fd-range" type="range" min="${t.mode === 'lose' ? hMin : Math.round(s.weight)}" max="${t.mode === 'lose' ? Math.round(s.weight) : Math.round(s.weight + 15)}" step="0.5" value="${gv}" aria-label="Goal weight in kg" oninput="document.getElementById('fdgv').textContent=this.value+' kg'" onchange="fdSetGoal('${p.id}',this.value)"><small style="display:block;font-size:12.5px;color:#5C5E66;margin-top:4px">Never below a BMI of 18.5 (${hMin} kg for your height)</small></div>` : ''}
  <div class="fd-c"><div class="fd-bmi" aria-hidden="true"><i style="flex:4.5;background:#D9E6FF"></i><i style="flex:4.5;background:#BFE3C4"></i><i style="flex:2;background:#F6DFAE"></i><i style="flex:7;background:#F3C7B8"></i></div><div class="fd-bmik"><span style="left:${pos}%"></span></div>
  <div class="fd-bmil"><span>Under 18.5</span><span>18.5–22.9</span><span>23–24.9</span><span>25+</span></div><p style="margin:10px 0 0;font-size:14px;line-height:1.45">BMI ${s.bmi} is ${band}. Indian cut-offs; above 23, waist size matters too.</p></div>
  <div class="fd-stats"><div><small>Resting need</small><b>${t.bmr ? t.bmr.toLocaleString('en-IN') : '–'}</b> <small style="display:inline">kcal</small></div><div><small>Daily need</small><b>${t.need ? t.need.toLocaleString('en-IN') : '–'}</b> <small style="display:inline">kcal</small></div><div><small>Your target</small><b>${t.kcal ? t.kcal.toLocaleString('en-IN') : '–'}</b> <small style="display:inline">kcal</small></div></div>
  ${when ? `<p style="margin:0 4px;font-size:14px;line-height:1.45">${when}</p>` : ''}
  ${writer(p) ? `<button class="fd-btn fdx-w" onclick="openVital()">Weigh in</button>` : ''}</div></div>`;
}
async function fdSetGoal(pid, v) { const s = FD.d[pid] && FD.d[pid].summary; if (!s) return; const pr = s.profile || {}; try { await fdApi(`/${pid}/profile`, { method: 'PUT', json: { mode: s.mode, style: pr.style || '', fasting: pr.fasting || [], cuisines: pr.cuisines || [], activity: pr.activity || 'sit', goal: +v, on: pr.on !== false } }); hap(10); fdLoad(pid, true); } catch (e) { toast(e.message) } }

/* Home: one strip with the day's meals, under the body (board "Home Today strip") */
function foodHome(p) {
  if (!p || !p.self || !can(p, 'all')) return '';
  fdCss(); const d = FD.d[p.id];
  if (!d) { fdLoad(p.id); return `<div id="fdhome" style="min-height:0"></div>`; }
  if (d.error) return `<div id="fdhome"></div>`;
  const s = d.summary;
  if (s.profile && s.profile.on === false) return '<div id="fdhome"></div>';
  if (!s.profile) { let off = ''; try { off = localStorage.getItem('uh-fdnudge') } catch (_) {} if (off) return '<div id="fdhome"></div>';
    return `<div id="fdhome" class="fd" style="${fdStyle(s)};margin-top:12px"><div class="fd-soon"><span class="fdx-ic" style="background:var(--fat)">${ic(FDI.fork, 'var(--fa)', 20)}</span><span class="fdx-tx"><b>Plan your plate</b><small>Meals, local dishes and home workouts, in four taps</small></span><button class="fd-add" onclick="openFoodSetup('${p.id}')">Start</button><button aria-label="Not now" onclick="try{localStorage.setItem('uh-fdnudge','1')}catch(_){};this.closest('#fdhome').innerHTML=''" style="border:0;background:none;width:36px;height:36px;display:grid;place-items:center;cursor:pointer">${ic('<path d="M6 6l12 12M18 6L6 18"/>', '#8E8E93', 16)}</button></div></div>`; }
  const got = new Set(d.meals.map(m => m.slot));
  return `<div id="fdhome" class="fd" style="${fdStyle(s)};margin-top:12px"><button class="fd-soon" onclick="S.tab='food';S.sub=0;history.replaceState(null,'','/app/food');renderAll()"><span class="fdx-ic" style="background:var(--fat)">${ic(FDI.fork, 'var(--fa)', 20)}</span><span class="fdx-tx"><b>Today's plate</b><small>${FDSLOTS.map(x => (got.has(x) ? '● ' : '○ ') + FDSLOTN[x]).join('  ')}</small></span>${s.targets.kcal && d.left != null ? `<span style="font-weight:700;font-size:15px;flex:none">${d.left >= 0 ? d.left.toLocaleString('en-IN') + ' left' : 'over'}</span>` : ''}</button></div>`;
}

/* Laptop rail */
function foodRail(p) {
  const d = FD.d[p.id]; if (!d || d.error) return '';
  const s = d.summary, sub = S.sub || 0, k = s.kid ? null : fdRtnFor(s), r = k && (FDRTN[k] || RTN[k]);
  /* For you and Body already show the body in the main column: the rail never shows a second one */
  const showFig = FDFIG[s.sex] && !s.kid && sub !== 'you' && sub !== 'bd';
  const st = d.streak && d.streak.days ? `<span class="fd-strk">${ic(FDI.flame, '#C2410C', 16)}<span><b>${d.streak.days}-day streak</b><br>${d.streak.freezesLeft} free days left</span></span>` : `<span class="fd-strk">${ic(FDI.flame, '#C2410C', 16)}<span>Log a meal to start a streak</span></span>`;
  const col = `${s.bmi ? `<span class="fdf-st"><small>BMI · Indian cut-offs</small><b>${s.bmi}</b></span>` : ''}${s.profile && s.profile.goal ? `<span class="fdf-st fdf-gl"><small>${s.weight} kg now · goal</small><b>${s.profile.goal} kg</b></span>` : s.weight ? `<span class="fdf-st"><small>Weight</small><b>${s.weight} kg</b></span>` : ''}${st}<button class="fd-add" style="align-self:flex-start" onclick="S.sub='bd';renderAll()">Body and goal</button>`;
  return `<div class="fd" style="${fdStyle(s)}">${showFig ? fdFig(s.sex, 340, col) : `<div class="fd-sect">Today's plate</div>${fdTodayList(p, d, d.pending || [])}${fdStreak(d)}`}
  <div class="fd-c" style="display:flex;align-items:center;gap:12px"><span style="flex:1;min-width:0"><small style="display:block;font-size:12.5px;color:#5C5E66">This week</small><b style="font-size:16px">${d.weekMin} of 150 minutes</b></span>${writer(p) && r ? `<button class="fd-btn" style="height:42px;font-size:14px;white-space:nowrap" onclick="fdStartMove('${p.id}','${k}')">Start ${esc(r.d.split(' · ')[0])}</button>` : ''}</div>
  ${writer(p) ? `<div class="fd-grid2"><button class="fd-btn" style="white-space:nowrap" onclick="fdPhoto('${d.nextSlot}',true)">${ic(FDI.cam, '#fff', 18)}Snap a meal</button><button class="fd-btn fdx-sec" onclick="openFoodAdd('${d.nextSlot}')">Type or pick</button></div>` : ''}</div>`;
}

/* ---------------------------------------------------------------- pages: set-up */
let FDSET = null;
function openFoodSetup(pid) {
  fdCss(); const p = P(pid) || P(); pid = p.id;
  const d = FD.d[pid];
  if (!d || d.error) { fdLoad(pid).then(() => openFoodSetup(pid)); return; }
  const s = d.summary, pr = s.profile || {};
  if (!FDSET || FDSET.pid !== pid) FDSET = { pid, mode: pr.mode || s.allowed[0].key, style: pr.style || '', activity: pr.activity || 'sit', fasting: pr.fasting || [] };
  const allowed = s.allowed, MSUB = { eat: 'Balanced plates, no counting needed', lose: 'About 0.5 kg a week, safely', gain: 'Strength days, protein from real food', gainw: 'More energy and protein, gently', strength: 'Protein and calcium, strength and balance', preg: 'Plate parts for you and the baby; no calorie cuts', mother: 'Plate parts while you recover and feed', growth: 'Plate parts for growing up; no calorie numbers' };
  const goal = allowed.map(m => `<button class="fd-opt${FDSET.mode === m.key ? ' fdx-on' : ''}" role="radio" aria-checked="${FDSET.mode === m.key}" onclick="FDSET.mode='${m.key}';openFoodSetup('${pid}')"><span class="fdx-rd">${FDSET.mode === m.key ? ic(FDI.tick, '#fff', 14) : ''}</span><span class="fdx-tx"><b>${esc(m.name)}</b><small>${esc(MSUB[m.key] || '')}</small></span></button>`).join('');
  const styles = [['veg', 'Vegetarian'], ['egg', 'Eggetarian'], ['nonveg', 'Non-veg'], ['vegan', 'Vegan'], ['jain', 'Jain']].map(([k, n]) => `<button class="fd-chip${FDSET.style === k ? ' fdx-on' : ''}" aria-pressed="${FDSET.style === k}" onclick="FDSET.style='${k}';openFoodSetup('${pid}')">${n}</button>`).join('');
  const acts = [['sit', 'Mostly sitting'], ['feet', 'On my feet'], ['physical', 'Physical work'], ['exercise', 'I exercise']].map(([k, n]) => `<button class="${FDSET.activity === k ? 'fdx-on' : ''}" aria-pressed="${FDSET.activity === k}" onclick="FDSET.activity='${k}';openFoodSetup('${pid}')">${n}</button>`).join('');
  const meLine = [s.height ? s.height + ' cm' : '', s.weight ? s.weight + ' kg' : '', s.allergies ? 'allergies: ' + s.allergies : 'no allergies listed'].filter(Boolean).join(' · ');
  page('Food & Move', `<div class="fd" style="${fdStyle({ mode: FDSET.mode })}">
  <div style="font-size:14px;font-weight:600;color:var(--fa)">${esc(p.self ? 'For you' : 'For ' + (firstName(p) || p.name))}</div>
  <div class="fd-sect">Goal</div><div class="fd-c" role="radiogroup" aria-label="Goal" style="padding:2px 16px">${goal}</div>
  ${s.pregnant || s.kid ? '' : `<div class="fd-sect">Food style</div><div class="fd-chips">${styles}</div>`}
  <div class="fd-sect">How active</div><div class="fd-seg" style="grid-template-columns:repeat(2,minmax(0,1fr))">${acts}</div>
  <div class="fd-c fd-tl"><div class="fd-row"><span class="fdx-tx"><small>Home cuisine · from your address</small><b>${esc(s.region)}</b></span><span class="fd-badge fdx-o">More regions soon</span></div><div class="fd-row"><span class="fdx-tx"><small>From the health profile</small><b style="font-size:15px">${esc(meLine)}</b></span><button class="fd-add" onclick="openProfile()">Edit</button></div></div>
  ${p.self && !fdDietOn() ? `<p style="margin:0 4px;font-size:13.5px;color:#5C5E66;line-height:1.45">Starting turns on diet mode: Food joins your tab bar in Insurance’s place. Insurance stays in your profile menu.</p>` : ''}
  <button class="fd-btn fdx-w" id="fdsave" onclick="fdSaveSetup('${pid}')"${!s.pregnant && !s.kid && !FDSET.style ? ' disabled' : ''}>${s.profile ? 'Save' : 'Start'}</button>
  ${!s.pregnant && !s.kid && !FDSET.style ? '<p style="margin:-4px 0 0;text-align:center;font-size:13px;color:#5C5E66">Pick a food style to continue</p>' : ''}</div>`, 'FOOD');
}
async function fdSaveSetup(pid) {
  const b = $('#fdsave'); if (b) { b.disabled = true; b.textContent = 'Saving…'; }
  try {
    const pr0 = (FD.d[pid] && FD.d[pid].summary && FD.d[pid].summary.profile) || {};
    await fdApi(`/${pid}/profile`, { method: 'PUT', json: { mode: FDSET.mode, style: FDSET.style, fasting: FDSET.fasting, cuisines: ['Tamil Nadu'], activity: FDSET.activity, goal: pr0.goal || null, on: true } });
    FDSET = null; FD.dishes = null; FD.w[pid] = null; await fdLoad(pid, true);
    closeL(); S.tab = 'food'; S.sub = 0; try { history.replaceState(null, '', '/app/food') } catch (_) {} renderAll(); toast('Saved');
  } catch (e) { if (b) { b.disabled = false; b.textContent = 'Try again'; } toast(e.message); }
}

/* ---------------------------------------------------------------- pages: logging */
function openFoodAdd(slot) {
  fdCss(); const p = P(); if (!writer(p)) return toast('Only ' + (firstName(p) || p.name) + ' or a guardian can log meals');
  slot = FDSLOTS.includes(slot) ? slot : 'lunch';
  const sx = sheetX('Log ' + FDSLOTN[slot].toLowerCase(), `<div class="fd" style="${fdStyle(FD.d[p.id] && FD.d[p.id].summary)};padding:4px 16px 20px">
   <div class="fd-c fd-tl" style="background:#F7F7F5">
   <button class="fd-row" data-k="cam"><span class="fdx-ic" style="background:var(--fat)">${ic(FDI.cam, 'var(--fa)', 18)}</span><span class="fdx-tx"><b>Take a photo</b><small>We read the plate; you confirm</small></span>${ic(FDI.chev, '#B4B6BC', 15)}</button>
   <button class="fd-row" data-k="gal"><span class="fdx-ic" style="background:var(--fat)">${ic(FDI.img, 'var(--fa)', 18)}</span><span class="fdx-tx"><b>Choose a photo</b><small>From your gallery</small></span>${ic(FDI.chev, '#B4B6BC', 15)}</button>
   <button class="fd-row" data-k="say"><span class="fdx-ic" style="background:var(--fat)">${ic(FDI.mic, 'var(--fa)', 18)}</span><span class="fdx-tx"><b>Say or type it</b><small>“2 idli, sambar” in English or Tamil</small></span>${ic(FDI.chev, '#B4B6BC', 15)}</button>
   <button class="fd-row" data-k="pick"><span class="fdx-ic" style="background:var(--fat)">${ic(FDI.list, 'var(--fa)', 18)}</span><span class="fdx-tx"><b>Pick from the list</b><small>Recent and Tamil Nadu dishes</small></span>${ic(FDI.chev, '#B4B6BC', 15)}</button>
   </div></div>`);
  sx.el.querySelectorAll('[data-k]').forEach(b => b.onclick = () => { const k = b.dataset.k; sx.close(); setTimeout(() => { if (k === 'cam' || k === 'gal') fdPhoto(slot, k === 'cam'); else if (k === 'say') openFoodSay(slot); else openFoodPick(slot); }, 220); });
}
function fdPhoto(slot, camera) {
  const inp = document.createElement('input'); inp.type = 'file'; inp.accept = 'image/*'; if (camera) inp.setAttribute('capture', 'environment');
  inp.onchange = async () => { const f = inp.files && inp.files[0]; if (!f) return; fdReading(slot); const p = P();
    if (!navigator.onLine) return fdPhotoFail(slot, 'offline');
    try { const fd = new FormData(); fd.append('photo', await fdShrink(f)); const r = await API(`/api/v2/food/${p.id}/read`, { method: 'POST', body: fd });
      if (!r.items || !r.items.length || r.issue) return fdPhotoFail(slot, r.issue || 'unreadable');
      FD.tray = { slot, source: 'photo', items: r.items, oil: 'normal' }; openFoodConfirm();
    } catch (e) { if (e.status === 428 || e.status === 403) return fdPhotoFail(slot, 'consent', e.message); fdPhotoFail(slot, 'error', e.message); } };
  inp.click();
}
function fdShrink(f) { return new Promise(res => { if (!/^image\//.test(f.type) || f.size < 900e3) return res(f); const img = new Image(), u = URL.createObjectURL(f); img.onload = () => { const k = Math.min(1, 1400 / Math.max(img.width, img.height)), c = document.createElement('canvas'); c.width = Math.round(img.width * k); c.height = Math.round(img.height * k); c.getContext('2d').drawImage(img, 0, 0, c.width, c.height); URL.revokeObjectURL(u); c.toBlob(b => res(b ? new File([b], 'meal.jpg', { type: 'image/jpeg' }) : f), 'image/jpeg', .82); }; img.onerror = () => res(f); img.src = u; }); }
function fdReading(slot) { page('Reading your plate', `<div class="fd" style="${fdStyle(FD.d[P().id] && FD.d[P().id].summary)}"><div class="fd-c fd-empty" style="padding:32px 18px"><span class="fdx-ei"><span class="fd-sk" style="width:40px;height:40px;border-radius:20px;display:block"></span></span><b>Reading your ${FDSLOTN[slot].toLowerCase()}</b><p>A few seconds. Nothing is saved until you confirm.</p></div></div>`, 'FOOD'); }
function fdPhotoFail(slot, why, msg) {
  const T = { offline: ['You are offline', 'Photo reading needs the internet. Type or pick the meal instead; it saves on this phone.'], consent: ['AI reading is off', msg || 'Allow AI reading in Settings → Privacy to read photos.'], off: ['Photo reading is not available', 'Type or pick the meal instead.'], blurry: ['We couldn’t read this photo', ''], too_dark: ['We couldn’t read this photo', ''], cut_off: ['We couldn’t read this photo', ''], not_food: ['That doesn’t look like a meal', 'Try again with the plate in the frame.'], unreadable: ['We couldn’t read this photo', ''], error: ['Something went wrong', msg || 'Please try again.'] }[why] || ['We couldn’t read this photo', ''];
  const tips = ['blurry', 'too_dark', 'cut_off', 'unreadable'].includes(why);
  page('Log ' + FDSLOTN[slot].toLowerCase(), `<div class="fd" style="${fdStyle(FD.d[P().id] && FD.d[P().id].summary)}"><h2 style="margin:0;font-size:28px;line-height:1.12;font-weight:800;letter-spacing:-.03em">${T[0]}</h2>${T[1] ? `<p style="margin:0;font-size:15px;color:#3A3C42;line-height:1.45">${esc(T[1])}</p>` : ''}
  ${tips ? `<div class="fd-c"><b style="display:block;font-size:15.5px;margin-bottom:6px">What helps</b><div style="display:flex;flex-direction:column;gap:8px;font-size:14px;color:#3A3C42"><span>Hold the phone above the plate</span><span>Turn on a light, avoid shadows</span><span>Keep the whole plate in the frame</span></div></div>` : ''}
  <div class="fd-grid2">${why === 'consent' ? `<button class="fd-btn" onclick="closeL();openPerms()">Open settings</button>` : why === 'offline' ? '' : `<button class="fd-btn" onclick="fdPhoto('${slot}',true)">Retake</button>`}<button class="fd-btn fdx-sec" onclick="openFoodSay('${slot}')">Type it instead</button></div>
  <p style="margin:0;text-align:center;font-size:12.5px;color:#5C5E66">Nothing was saved. The photo was not kept.</p></div>`, 'FOOD');
}
let FDREC = null;
function openFoodSay(slot) {
  const p = P(), lang = (window.UHL && UHL.lang && UHL.lang()) || 'en', sr = window.SpeechRecognition || window.webkitSpeechRecognition;
  page('Log ' + FDSLOTN[slot].toLowerCase(), `<div class="fd" style="${fdStyle(FD.d[p.id] && FD.d[p.id].summary)}">
  <label for="fdsay" style="font-size:15px;font-weight:600">What did you eat?</label>
  <textarea id="fdsay" rows="3" maxlength="300" placeholder="2 idli, sambar, coconut chutney" style="width:100%;border:0;border-radius:20px;padding:14px 16px;font:inherit;font-size:16px;resize:none;background:#fff;box-shadow:inset 0 0 0 1px #E3E3DF;line-height:1.45"></textarea>
  <div class="fd-grid2">${sr ? `<button class="fd-btn fdx-sec" id="fdmic">${ic(FDI.mic, '#111214', 18)}Speak</button>` : '<span></span>'}<button class="fd-btn" id="fdgo">Read it</button></div>
  <p style="margin:0;font-size:13px;color:#5C5E66;line-height:1.45">Works in English and Tamil. Separate items with commas. You check everything before it saves.</p></div>`, 'FOOD');
  const go = async () => { const t = ($('#fdsay').value || '').trim(); if (!t) return toast('Type what you ate'); const b = $('#fdgo'); b.disabled = true; b.textContent = 'Reading…';
    try { const fd = new FormData(); fd.append('text', t); const r = navigator.onLine ? await API(`/api/v2/food/${p.id}/read`, { method: 'POST', body: fd }) : { items: fdLocalWords(t) }; FD.tray = { slot, source: FDREC ? 'voice' : 'text', items: r.items, oil: 'normal' }; FDREC = null; openFoodConfirm(); }
    catch (e) { b.disabled = false; b.textContent = 'Read it'; toast(e.message); } };
  $('#fdgo').onclick = go;
  const m = $('#fdmic'); if (m && sr) m.onclick = () => { try { const r = new sr(); r.lang = lang === 'ta' ? 'ta-IN' : lang === 'te' ? 'te-IN' : lang === 'hi' ? 'hi-IN' : 'en-IN'; r.interimResults = true; r.onresult = e => { $('#fdsay').value = Array.from(e.results).map(x => x[0].transcript).join(' '); }; r.onend = () => { m.textContent = 'Speak'; FDREC = 1; }; r.start(); m.textContent = 'Listening…'; } catch (_) { toast('Voice input is not available here'); } };
  setTimeout(() => { const t = $('#fdsay'); if (t && matchMedia('(pointer:fine)').matches) t.focus(); }, 300);
}
function fdLocalWords(t) { return String(t).split(/,|\band\b/).map(x => x.trim()).filter(Boolean).map(x => { const d = (FD.dishes || []).find(y => new RegExp('\\b' + y.name.toLowerCase().replace(/[^a-z ]/g, '') + '\\b').test(x.toLowerCase())); return d ? { id: d.id, name: d.name, qty: 1 } : { id: '', name: x.slice(0, 60), qty: 1, unknown: true }; }); }
function openFoodPick(slot, adding) {
  const p = P(); fdDishes().then(list => {
    const tray = adding && FD.tray ? FD.tray : { slot, source: 'tap', items: [], oil: 'normal' };
    const q = (FD.pickQ || '').toLowerCase();
    const rows = list.filter(d => d.fit !== 'no' || q).filter(d => !q || (d.name + ' ' + d.ta).toLowerCase().includes(q)).sort((a, b) => (b.slots.includes(slot) - a.slots.includes(slot))).slice(0, 40);
    page('Pick ' + FDSLOTN[slot].toLowerCase(), `<div class="fd" style="${fdStyle(FD.d[p.id] && FD.d[p.id].summary)}">
    <input id="fdq" type="search" value="${esc(FD.pickQ || '')}" placeholder="Search dishes" aria-label="Search dishes" style="height:46px;border:0;border-radius:23px;padding:0 18px;font:inherit;font-size:16px;background:#fff;box-shadow:inset 0 0 0 1px #E3E3DF">
    <div class="fd-c fd-tl">${rows.map(d => `<button class="fd-row" onclick="fdPickAdd('${d.id}','${slot}',${adding ? 1 : 0})"><span class="fdx-tx"><b>${esc(d.name)}</b><small>${esc(d.serving)}${d.kcal ? ' · ' + fdKcal(d.kcal) + ' kcal' : ''}</small></span>${d.fit ? fdBadge(d.fit) : ''}</button>`).join('') || '<p style="margin:12px 0;color:#5C5E66">No dish matches. Use “Say or type it” to add your own.</p>'}</div></div>`, 'FOOD');
    const inp = $('#fdq'); let tm; inp.oninput = () => { clearTimeout(tm); tm = setTimeout(() => { FD.pickQ = inp.value; const pos = inp.selectionStart; openFoodPick(slot, adding); const n = $('#fdq'); if (n) { n.focus(); try { n.setSelectionRange(pos, pos) } catch (_) {} } }, 250); };
  }).catch(e => toast(e.message));
}
function fdPickAdd(id, slot, adding) { const d = fdDish(id); if (!d) return; if (!adding || !FD.tray) FD.tray = { slot, source: 'tap', items: [], oil: 'normal' }; const have = FD.tray.items.find(x => x.id === id); if (have) have.qty = Math.min(6, (have.qty || 1) + 1); else FD.tray.items.push({ id, name: d.name, qty: 1 }); FD.pickQ = ''; openFoodConfirm(); }
function openFoodConfirm() {
  const p = P(), t = FD.tray; if (!t) return;
  fdDishes().then(() => {
    const kids = FD.d[p.id] && FD.d[p.id].summary && FD.d[p.id].summary.kid;
    const kc = it => { const d = fdDish(it.id); const k = d ? d.kcal : it.kcal; if (!k) return null; const f = d && d.fat >= 5 ? (t.oil === 'less' ? .9 : t.oil === 'more' ? 1.12 : 1) : 1; return [Math.round(k[0] * it.qty * f), Math.round(k[1] * it.qty * f)]; };
    const tot = t.items.reduce((a, it) => { const k = kc(it) || [0, 0]; return [a[0] + k[0], a[1] + k[1]]; }, [0, 0]), prot = t.items.reduce((a, it) => { const d = fdDish(it.id); return a + (d ? d.protein * it.qty : it.protein || 0); }, 0);
    const n = t.items.length;
    const rows = t.items.map((it, i) => { const d = fdDish(it.id), k = kc(it), q = it.qty === .5 ? '½' : it.qty; return `<div class="fd-item"><span class="fdx-tx"><b>${esc(d ? d.name : (it.name || '').charAt(0).toUpperCase() + (it.name || '').slice(1))}${!d ? ' <span class="fd-badge fdx-o" style="vertical-align:2px">estimated</span>' : ''}</b><small>${esc(d ? (it.qty === 1 ? d.serving : q + ' × ' + d.serving) : (it.portion || ''))}${k && !kids ? ' · ' + fdKcal(k) + ' kcal' : ''}</small></span><span class="fd-qty"><button aria-label="Less ${esc(d ? d.name : it.name)}" onclick="fdQty(${i},-1)">${ic(FDI.minus, '#111214', 16)}</button><span>${q}</span><button aria-label="More ${esc(d ? d.name : it.name)}" onclick="fdQty(${i},1)">${ic(FDI.plus, '#111214', 16)}</button></span></div>`; }).join('');
    const oil = ['less', 'normal', 'more'].map(o => `<button role="radio" aria-checked="${t.oil === o}" class="${t.oil === o ? 'fdx-on' : ''}" onclick="FD.tray.oil='${o}';openFoodConfirm()">${o[0].toUpperCase() + o.slice(1)}</button>`).join('');
    const title = t.source === 'photo' ? `We see <span style="display:inline-block;background:var(--fa);color:#fff;border-radius:999px;padding:0 11px">${n}</span> thing${n === 1 ? '' : 's'}` : `${n} thing${n === 1 ? '' : 's'} to log`;
    page(FDSLOTN[t.slot], `<div class="fd" style="${fdStyle(FD.d[p.id] && FD.d[p.id].summary)}">
    <h2 style="margin:0;font-size:28px;line-height:1.12;font-weight:800;letter-spacing:-.03em">${title}</h2>
    <div class="fd-seg" role="radiogroup" aria-label="Meal" style="grid-template-columns:repeat(4,minmax(0,1fr))">${FDSLOTS.map(s => `<button role="radio" aria-checked="${t.slot === s}" class="${t.slot === s ? 'fdx-on' : ''}" onclick="FD.tray.slot='${s}';openFoodConfirm()">${FDSLOTN[s]}</button>`).join('')}</div>
    <div class="fd-c" style="padding:4px 16px">${rows || '<p style="color:#5C5E66">Nothing yet.</p>'}</div>
    <button class="fd-btn fdx-sec fdx-w" style="height:46px" onclick="openFoodPick('${t.slot}',1)">${ic(FDI.plus, '#111214', 18)}Add something we missed</button>
    ${n ? `<div><div style="font-size:14px;font-weight:600;margin:0 4px 8px">Cooked with oil or ghee?</div><div class="fd-seg" role="radiogroup" aria-label="Oil used" style="grid-template-columns:repeat(3,minmax(0,1fr))">${oil}</div></div>` : ''}
    ${n && !kids ? `<div style="display:flex;justify-content:space-between;align-items:baseline;padding:0 4px"><span style="font-size:14px;color:#5C5E66">About</span><b style="font-size:17px">${fdKcal(tot)} kcal · ${Math.round(prot)} g protein</b></div>` : ''}
    <button class="fd-btn fdx-w" id="fdok"${n ? '' : ' disabled'} onclick="fdSaveMeal()">Confirm ${FDSLOTN[t.slot].toLowerCase()}</button>
    <p style="margin:0;text-align:center;font-size:12.5px;color:#5C5E66">${t.source === 'photo' ? 'Photo deleted after reading · ' : ''}Values are approximate per home serving.</p></div>`, 'FOOD');
  });
}
function fdQty(i, dir) { const it = FD.tray.items[i]; if (!it) return; const steps = [.5, 1, 1.5, 2, 3, 4]; let k = steps.indexOf(it.qty); if (k < 0) k = 1; k += dir; if (k < 0) { FD.tray.items.splice(i, 1); } else it.qty = steps[Math.min(steps.length - 1, k)]; hap(6); openFoodConfirm(); }
async function fdSaveMeal() {
  const p = P(), t = FD.tray; if (!t || !t.items.length) return;
  const now = new Date(), tm = String(now.getHours()).padStart(2, '0') + ':' + String(now.getMinutes()).padStart(2, '0');
  const body = { day: today(), slot: t.slot, time: tm, source: t.source, oil: t.oil, items: t.items.map(it => it.id ? { id: it.id, qty: it.qty } : { name: it.name, qty: it.qty, kcal: it.kcal || [], protein: it.protein || 0 }) };
  const b = $('#fdok'); if (b) { b.disabled = true; b.textContent = 'Saving…'; }
  if (!navigator.onLine) { const q = fdQ(); q.push({ pid: p.id, body }); fdQset(q); FD.tray = null; fdQueueApply(p.id); closeL(); renderAll(); return toast('Saved on this phone · syncs when you’re online'); }
  try { await fdApi(`/${p.id}/meals`, { json: body }); FD.tray = null; await fdLoad(p.id, true); closeL(); if (S.tab !== 'food') { S.tab = 'food'; S.sub = 0; } renderAll(); toast('Saved'); }
  catch (e) { if (b) { b.disabled = false; b.textContent = 'Try again'; } toast(e.message); }
}
function openFoodMeal(id) {
  const p = P(), d = FD.d[p.id]; const m = d && d.meals.find(x => x.id === id); if (!m) return;
  page(FDSLOTN[m.slot] + (m.time ? ' · ' + fdT12(m.time) : ''), `<div class="fd" style="${fdStyle(d.summary)}"><div class="fd-c" style="padding:4px 16px">${m.items.map(i => `<div class="fd-item"><span class="fdx-tx"><b>${esc(i.name)}</b><small>${esc(i.qty !== 1 ? i.qty + ' × ' + (i.serving || 'serving') : i.serving || '')}${i.kcal && !d.summary.kid ? ' · ' + fdKcal(i.kcal) + ' kcal' : ''}${i.protein ? ' · ' + i.protein + ' g protein' : ''}</small></span>${i.id ? `<button class="fd-add" onclick="openDish('${i.id}')">Dish</button>` : ''}</div>`).join('')}</div>
  ${writer(p) ? `<button class="fd-btn fdx-sec fdx-w" style="color:#C4291C" onclick="fdDelMeal('${id}')">Delete this meal</button>` : ''}</div>`, 'FOOD');
}
async function fdDelMeal(id) { if (!await uhConfirm('Delete this meal?')) return; try { await fdApi('/meals/' + id, { method: 'DELETE' }); await fdLoad(P().id, true); closeL(); renderAll(); toast('Deleted'); } catch (e) { toast(e.message) } }

/* ---------------------------------------------------------------- pages: dishes */
async function openDish(id) {
  fdCss(); const p = P();
  try {
    const x = await fdApi('/dishes/' + id + (p && can(p, 'all') ? '?pid=' + p.id : ''));
    const s = FD.d[p.id] && FD.d[p.id].summary, dark = S.tab === 'food' && S.sub === 'you' && s && s.route.who !== 'doctor';
    const why = (x.why || []).map(w => `<div class="fd-why">${ic(FDI.tick, dark ? '#A6E06B' : '#1A7F37', 16)}<span><b>${esc(w.t)}</b> · ${esc(w.s)}</span></div>`).join('');
    const con = (x.consider || []).map(w => `<div class="fd-why">${ic(FDI.warn, '#B7791F', 16)}<span><b>${esc(w.t)}</b> · ${esc(w.s)}</span></div>`).join('');
    const vid = (x.videos || [])[0];
    const html = `<div class="${dark ? 'fd-dk' : 'fd'}" style="${dark ? '' : fdStyle(s)}">
    ${vid ? `<div class="fd-vid" id="fdvid"><button class="fd-btn" style="background:#fff;color:#111214" onclick="fdPlay('${esc(vid.yt)}')">${ic(FDI.play, '#111214', 18)}Play cooking video</button><small style="position:absolute;left:12px;bottom:10px;color:#D6D2CA">${esc(vid.channel || '')} · YouTube</small></div>` : `<a class="fd-soon" href="https://www.youtube.com/results?search_query=${encodeURIComponent(x.name + ' recipe tamil')}" target="_blank" rel="noopener" style="text-decoration:none"><span class="fdx-ic" style="background:#FDECEA">${ic(FDI.play, '#C4291C', 18)}</span><span class="fdx-tx"><b>Cooking videos on YouTube</b><small>Our editor is choosing one for this dish</small></span>${ic(FDI.chev, '#B4B6BC', 16)}</a>`}
    <div><h2 style="margin:0;font-size:28px;line-height:1.12;font-weight:800;letter-spacing:-.03em">${esc(x.name)}</h2><div lang="ta" style="font-size:15px;color:${dark ? '#A9B3A5' : '#5C5E66'};margin-top:3px">${esc(x.ta)} · ${esc(x.serving)}</div></div>
    <div style="display:flex;gap:8px;flex-wrap:wrap">${x.fit ? fdBadge(x.fit) : ''}<span class="fd-badge fdx-s">Dish score: ${esc(x.score)}</span>${x.gi ? `<span class="fd-badge fdx-o">${esc(x.gi[0].toUpperCase() + x.gi.slice(1))} GI (measured)</span>` : ''}</div>
    <div class="fd-c fd-dl">${x.kcal ? `<div><b>${fdKcal(x.kcal)}</b><small>kcal</small></div>` : ''}<div><b>${x.protein} g</b><small>protein</small></div><div><b>${x.fibre} g</b><small>fibre</small></div><div><b>${x.carbs} g</b><small>carbs</small></div>${x.kcal ? '' : `<div><b>${x.fat} g</b><small>fat</small></div>`}</div>
    ${why || con ? `<div class="fd-c">${why ? `<div class="fd-sect" style="margin:0 0 4px">Why it fits you</div>${why}` : ''}${con ? `<div class="fd-sect" style="margin:8px 0 4px">To consider</div>${con}` : ''}</div>` : ''}
    ${(x.ingredients || []).length ? `<div class="fd-c"><div class="fd-h"><b>Ingredients</b><small>${esc(x.serving)}</small></div><div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px 14px;font-size:14px;line-height:1.4">${x.ingredients.map(i => `<span>${esc(i)}</span>`).join('')}</div></div>` : ''}
    ${(x.steps || []).length ? `<div class="fd-c"><div class="fd-h"><b>Recipe</b><small>${x.steps.length} steps · our own words</small></div>${x.steps.map((st, i) => `<div class="fd-step"><i style="${dark ? 'background:#2A3428' : ''}">${i + 1}</i><span>${esc(st)}</span></div>`).join('')}</div>` : ''}
    <p style="margin:0 4px;font-size:11.5px;line-height:1.45;color:${dark ? '#8E978A' : '#5C5E66'}">Approximate values for a home serving; a dietitian checks each dish. Not medical advice.</p>
    ${writer(p) && x.fit !== 'no' ? `<button class="fd-btn fdx-w" onclick="fdLogDish('${x.id}')">Log as ${esc(FDSLOTN[(FD.d[p.id] && FD.d[p.id].nextSlot) || 'lunch'].toLowerCase())}</button>` : ''}</div>`;
    page(x.name, html, 'FOOD');
  } catch (e) { toast(e.message); }
}
function fdPlay(yt) { const v = $('#fdvid'); if (!v || !/^[\w-]{6,20}$/.test(yt)) return; v.innerHTML = `<iframe src="https://www.youtube-nocookie.com/embed/${yt}?autoplay=1&rel=0&playsinline=1" title="Cooking video" allow="autoplay; encrypted-media; picture-in-picture" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe>`; }
function fdLogDish(id) { const p = P(), d = FD.d[p.id]; FD.tray = { slot: (d && d.nextSlot) || 'lunch', source: 'tap', items: [{ id, name: '', qty: 1 }], oil: 'normal' }; fdDishes().then(() => { FD.tray.items[0].name = (fdDish(id) || {}).name || ''; openFoodConfirm(); }); }
async function openFoodGoal(goal) {
  fdCss(); const p = P(), N = { sugar: 'Steady sugar', protein: '12 g+ protein', lowoil: 'Low oil', all: 'Dishes that fit you' };
  try {
    const r = await fdApi(`/dishes?pid=${p.id}${goal !== 'all' ? '&goal=' + goal : ''}`);
    const rows = r.dishes.filter(d => d.fit !== 'no');
    page(N[goal] || 'Dishes', `<div class="fd-dk"><p class="fdx-mut" style="margin:0 2px;font-size:13.5px;line-height:1.45">${rows.length} dishes from the Tamil Nadu library, best fit first.</p><div class="fd-c fd-tl">${rows.map(d => `<button class="fd-row" onclick="openDish('${d.id}')"><span class="fdx-tx"><b>${esc(d.name)}</b><small>${esc(d.serving)}${d.kcal && !(FD.d[p.id] && FD.d[p.id].summary.kid) ? ' · ' + fdKcal(d.kcal) + ' kcal' : ''} · ${d.protein} g protein</small></span>${fdBadge(d.fit)}</button>`).join('')}</div></div>`, 'FOOD');
  } catch (e) { toast(e.message); }
}

/* ---------------------------------------------------------------- pages: family kitchen, tiffin, WhatsApp, tabs */
async function openFamilyKitchen(k) {
  fdCss(); const sl = new Date().getHours() < 15 ? 'lunch' : 'dinner';
  try {
    if (!FD.fam || Date.now() - FD.famAt > 10 * 60e3) { FD.fam = await fdApi('/family?slot=' + sl + '&day=' + today()); FD.famAt = Date.now(); }
    const f = FD.fam; if (!f.sets.length) return page('Family kitchen', `<div class="fd"><div class="fd-c fd-empty"><span class="fdx-ei">${ic(FDI.people, '#2F5BFF', 30)}</span><b>No shared dinner fits everyone yet</b><p>Allergies or food styles at home rule out the sets we have. More dishes are coming.</p></div></div>`, 'FOOD');
    const i = Math.min(+k || 0, f.sets.length - 1), set = f.sets[i];
    const ppl = set.plates.map(x => { const q = P(x.id) || {}; return `<div class="fd-plate"><span class="fdx-av" style="background:${q.color || '#2F5BFF'}">${esc((firstName(q) || q.name || '?')[0])}</span><span class="fdx-tx"><b>${esc(q.self ? (firstName(q) || q.name) + ' (you)' : firstName(q) || q.name || '')}</b><span class="fdx-md">${esc(x.mode)}</span><small>${esc(x.note)}</small></span></div>`; }).join('');
    const days = f.sets.slice(0, 3).map((s, j) => `<div class="${j === i ? 'fdx-on' : ''}"><small>${j === 0 ? 'Option 1' : 'Option ' + (j + 1)}</small><b>${esc(s.name)}</b></div>`).join('');
    page('Family kitchen', `<div class="fd" style="--fa:#2F5BFF;--fat:#EAF0FF">
    <h2 style="margin:0;font-size:30px;line-height:1.1;font-weight:800;letter-spacing:-.035em">One ${sl}, <span style="display:inline-block;background:var(--fa);color:#fff;border-radius:999px;padding:0 12px">${set.plates.length}</span> plates</h2>
    <div class="fd-c"><b style="display:block;font-size:17px">${esc(set.name)}</b><small style="display:block;font-size:13.5px;color:#5C5E66;margin:4px 0 8px">Tamil Nadu · ${set.mins} min · fits everyone at home</small><span class="fd-badge fdx-g">Safe for all ${set.plates.length} profiles</span></div>
    <div class="fd-c" style="padding:2px 16px">${ppl}</div>
    ${f.tip ? `<div class="fd-note">${ic(FDI.spark, 'var(--fa)', 18)}<span>${esc(f.tip)}</span></div>` : ''}
    ${f.sets.length > 1 ? `<div class="fd-c"><div class="fd-h"><b>Other options</b><small>tap to switch</small></div><div class="fd-mini">${f.sets.slice(0, 3).map((s, j) => `<div class="${j === i ? 'fdx-on' : ''}" role="button" tabindex="0" style="cursor:pointer" onclick="openFamilyKitchen(${j})"><small>Option ${j + 1}</small><b>${esc(s.name)}</b></div>`).join('')}</div></div>` : ''}
    <div class="fd-grid2"><button class="fd-btn fdx-sec" onclick="fdFamGrocery(${i})">Grocery list</button><button class="fd-btn" onclick="fdFamCook(${i})">Cook this</button></div></div>`, 'FOOD');
  } catch (e) { toast(e.message); }
}
function fdFamGrocery(i) { const set = FD.fam.sets[i]; Promise.all(set.dishes.map(d => fdApi('/dishes/' + d.id))).then(ds => { const items = [...new Set(ds.flatMap(x => x.ingredients || []))]; page('Grocery list', `<div class="fd"><div class="fd-c fd-tl">${items.map(k => `<label class="fd-row" style="cursor:pointer"><input type="checkbox" style="width:22px;height:22px;accent-color:#2F5BFF;flex:none"><span class="fdx-tx"><b style="font-weight:500">${esc(k)}</b></span></label>`).join('')}</div><p style="margin:0 4px;font-size:12.5px;color:#5C5E66">Quantities are for one serving; multiply by the plates at home.</p></div>`, 'FOOD'); }).catch(e => toast(e.message)); }
function fdFamCook(i) { const set = FD.fam.sets[i], p = P(); if (!writer(p)) return toast('Saved as tonight’s plan'); FD.tray = { slot: new Date().getHours() < 15 ? 'lunch' : 'dinner', source: 'plan', items: set.dishes.map(d => ({ id: d.id, name: d.name, qty: 1 })), oil: 'normal' }; openFoodConfirm(); }
function openTiffin(kind) {
  fdCss(); const isD = kind === 'dietitian', on = fdSvcOn(isD ? 'dietitian' : 'tiffin');
  page(isD ? 'Dietitian' : 'Healthy tiffin', `<div class="fd"><div class="fd-c fd-empty"><span class="fdx-ei">${ic(isD ? FDI.people : FDI.bag, 'var(--fa)', 30)}</span><b>${isD ? 'Registered dietitians join soon' : 'Healthy tiffin from home cooks'}</b><p>${isD ? 'A registered dietitian will make your full plan from your reports, inside the app. Until then, the ideas in Week fit your reports.' : 'FSSAI-registered home cooks near you, each tiffin with the same Fit score as your plan. Opens when partner cooks join.'}</p>${on ? '' : `<button class="fd-btn" onclick="fdNotify('${isD ? 'dietitian' : 'tiffin'}')">Tell me when it opens</button>`}</div></div>`, 'FOOD');
}
function openFoodWhatsApp() { fdCss(); page('Log on WhatsApp', `<div class="fd"><div class="fd-c fd-empty"><span class="fdx-ei">${ic(FDI.chat, 'var(--fa)', 30)}</span><b>Send a meal photo or a voice note</b><p>Send your plate or say “2 idli, sambar” in Tamil to Urban Health on WhatsApp, and it lands in your log. Coming soon, through WhatsApp’s official business messaging.</p><button class="fd-btn" onclick="fdNotify('whatsapp')">Tell me when it opens</button></div></div>`, 'FOOD'); }
function fdNotify(k) { try { const s = JSON.parse(localStorage.getItem('uh-fdwant') || '[]'); if (!s.includes(k)) s.push(k); localStorage.setItem('uh-fdwant', JSON.stringify(s)); } catch (_) {} toast('We’ll tell you when it opens'); closeL(); }
async function fdShareWeek(pid) {
  const p = P(pid); try {
    const since = new Date(); since.setDate(since.getDate() - 6); const s0 = since.toISOString().slice(0, 10);
    const rows = await API(`/api/v2/people/${pid}/records?kind=meal&since=${s0}`);
    const by = {}; rows.forEach(m => { (by[m.day] = by[m.day] || []).push(m); });
    const txt = [`Meals this week · ${p.name}`, ...Object.keys(by).sort().map(d => `${d}: ` + by[d].sort((a, b) => FDSLOTS.indexOf(a.slot) - FDSLOTS.indexOf(b.slot)).map(m => FDSLOTN[m.slot] + ' – ' + (m.items || []).map(i => i.name).join(', ')).join('; '))].join('\n');
    if (navigator.share) await navigator.share({ title: 'Meals this week', text: txt }); else { await navigator.clipboard.writeText(txt); toast('Copied. Paste it to your doctor.'); }
  } catch (e) { if (e && e.name !== 'AbortError') toast(e.message || 'Could not share'); }
}

/* Diet mode decides the Food tab: while it is on, Food sits in the tab bar (in Insurance's place unless the person chose
   otherwise in Your tabs); while it is off, there is no Food tab. It is kept with the person's diet profile on the server,
   so phone and laptop agree; this phone remembers the last answer so the tab bar is right on the very first paint. */
const FDTABS = ['records', 'meds', 'food', 'cover', 'visits'], FDDEF = ['records', 'meds', 'cover', 'visits'];
function fdDietOn() {
  const me = typeof ME !== 'undefined' && ME && ME.me, d = me && FD.d[me];
  if (d && !d.error && d.summary) { const pr = d.summary.profile, on = !!(pr && pr.on !== false); try { localStorage.setItem('uh-diet', on ? '1' : '0') } catch (_) {} return on; }
  try { return localStorage.getItem('uh-diet') === '1' } catch (_) { return false }
}
function fdTabsGet() { let t = null; try { t = JSON.parse(localStorage.getItem('uh-tabs') || 'null') } catch (_) {} return Array.isArray(t) && t.length === 4 && new Set(t).size === 4 && t.every(x => FDTABS.includes(x)) ? t : null; }
function fdTabsSet(t) { try { localStorage.setItem('uh-tabs', JSON.stringify(t)) } catch (_) {} }
/* the four tabs after Home, as they show now */
/* A new family starts with the tabs that have something in them. Insurance and Appointments join the bar when the
   family adds a card or a visit, when the service goes live, or when the family chooses its own four in Your tabs.
   Until then both stay one tap away in the profile menu. The last answer is kept on the phone so the bar does not jump. */
function fdQuiet() {
  if (fdTabsGet()) return [];
  let last = null; try { last = JSON.parse(localStorage.getItem('uh-quiet') || 'null') } catch (_) {}
  if (!Array.isArray(last)) last = ['cover', 'visits'];
  if (typeof ME === 'undefined' || !ME || !ME.people || typeof SVC === 'undefined' || !SVC) return last;
  const recs = ME.people.flatMap(p => (typeof REC !== 'undefined' && REC[p.id]) || []), q = [];
  const visits = recs.some(r => r.kind === 'visit' || r.kind === 'visitnote') || (typeof APPTS !== 'undefined' && APPTS && APPTS.length);
  if (SVC.visits !== true && !visits) q.push('visits');
  const cov = typeof COVC !== 'undefined' ? COVC : null;
  if (cov ? !cov.length : last.includes('cover')) q.push('cover');
  try { localStorage.setItem('uh-quiet', JSON.stringify(q)) } catch (_) {}
  return q;
}
function fdTabsEff() { const q = fdQuiet(); return fdTabsBase().filter(k => !q.includes(k)); }
function fdTabsBase() {
  const t = (fdTabsGet() || FDDEF).slice();
  if (fdDietOn()) { if (!t.includes('food')) { const i = t.indexOf('cover'); t[i >= 0 ? i : 3] = 'food'; } }
  else if (t.includes('food')) t[t.indexOf('food')] = FDDEF.find(k => !t.includes(k));
  return t;
}
function fdTabsHas(k) { return fdTabsEff().includes(k); }
function tabsNow() {
  const ALL = { summary: ['summary', 'Home', `<path d="M4 11l8-7 8 7v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z"/>`], records: ['records', 'Lab', `<path d="M9.5 3h5M10.5 3v6L5 19.5A1 1 0 0 0 6 21h12a1 1 0 0 0 .9-1.5L13.5 9V3"/><path d="M7.5 15h9"/>`], meds: ['meds', 'Medicine', null], cover: ['cover', 'Insurance', null], visits: ['visits', 'Appointments', `<rect x="4" y="5" width="16" height="15" rx="3"/><path d="M4 9.5h16M8.5 3v4M15.5 3v4"/>`], food: ['food', 'Food', FDI.fork] };
  return [ALL.summary, ...fdTabsEff().map(k => ALL[k])];
}
/* Diet mode: one switch, in Settings and on the Food set-up */
function openDietMode() {
  fdCss(); const me = ME.me, d = FD.d[me];
  if (!d || d.error) { fdLoad(me, true).then(() => FD.d[me] && !FD.d[me].error ? openDietMode() : toast('Could not load. Try again.')); return; }
  const s = d.summary, pr = s.profile, on = fdDietOn();
  const STY = { veg: 'Vegetarian', egg: 'Eggetarian', nonveg: 'Non-veg', vegan: 'Vegan', jain: 'Jain' };
  page('Diet mode', `<div class="fd" style="${fdStyle(s)}">
  <div class="fd-c" style="display:flex;align-items:center;gap:12px"><span class="fdx-tx" style="flex:1;min-width:0"><b style="display:block;font-size:17px">Diet mode</b><small style="display:block;font-size:13.5px;color:#5C5E66;line-height:1.4">${on ? 'On · Food is in your tab bar' : 'Off · no Food tab'}</small></span>
  <button role="switch" aria-checked="${on}" aria-label="Diet mode" id="fddm" onclick="fdDietSet(${on ? 0 : 1})" style="width:59px;height:44px;border:0;background:none;padding:0;display:grid;place-items:center;flex:none;cursor:pointer"><span style="width:51px;height:31px;border-radius:16px;background:${on ? '#34C759' : '#E5E5EA'};position:relative;display:block;transition:background .2s"><i style="position:absolute;top:2px;${on ? 'right' : 'left'}:2px;width:27px;height:27px;border-radius:14px;background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.25)"></i></span></button></div>
  ${pr ? `<div class="fd-c fd-tl"><div class="fd-row"><span class="fdx-tx"><small>Goal</small><b>${esc(s.modeName)}${pr.goal ? ' · ' + pr.goal + ' kg' : ''}</b></span><button class="fd-add" onclick="openFoodSetup('${me}')">Change</button></div>${pr.style ? `<div class="fd-row"><span class="fdx-tx"><small>Food style</small><b>${esc(STY[pr.style] || pr.style)}</b></span></div>` : ''}</div>` : ''}
  <p style="margin:0 4px;font-size:13.5px;color:#5C5E66;line-height:1.5">With diet mode on, the Food tab shows your plate for the day, meal ideas from Tamil Nadu dishes, home workouts and your body numbers. Turning it off hides the tab; your settings and the meals you logged are kept.</p></div>`, 'YOU');
}
async function fdDietSet(on) {
  const me = ME.me, d = FD.d[me], pr = d && d.summary && d.summary.profile;
  if (on && !pr) { closeL(); setTimeout(() => openFoodSetup(me), 220); return; }
  const b = $('#fddm'); if (b) b.disabled = true;
  try {
    await fdApi(`/${me}/profile`, { method: 'PUT', json: { mode: d.summary.mode, style: pr.style || '', fasting: pr.fasting || [], cuisines: pr.cuisines || [], activity: pr.activity || 'sit', goal: pr.goal || null, on: !!on } });
    await fdLoad(me, true); hap(10);
    if (!on && S.tab === 'food') { S.tab = 'summary'; S.sub = 0; try { history.replaceState(null, '', '/app/summary') } catch (_) {} }
    renderAll(); openDietMode(); toast(on ? 'Diet mode on · Food is in your tab bar' : 'Diet mode off');
  } catch (e) { if (b) b.disabled = false; toast(e.message); }
}
let FDTSEL = null;
function openYourTabs() {
  fdCss(); if (!FDTSEL) FDTSEL = fdTabsBase().slice(); const dOn = fdDietOn();
  const N = { records: ['Lab', 'Reports and tests'], meds: ['Medicine', 'Reminders and orders'], food: ['Food', 'Meals, body, workouts'], cover: ['Insurance', 'Cards, claims, schemes'], visits: ['Appointments', 'Doctors and vaccines'] };
  const order = [...FDTSEL, ...FDTABS.filter(k => !FDTSEL.includes(k) && k !== 'food')];
  const rows = order.map((k, i) => { const on = FDTSEL.includes(k), j = FDTSEL.indexOf(k); return `<div class="fd-row"><span class="fd-ord">${on ? `<button aria-label="Move ${N[k][0]} earlier" ${j === 0 ? 'disabled' : ''} onclick="fdTabMove('${k}',-1)">${ic('<path d="M6 15l6-6 6 6"/>', '#3A3C42', 16)}</button><button aria-label="Move ${N[k][0]} later" ${j === 3 ? 'disabled' : ''} onclick="fdTabMove('${k}',1)">${ic('<path d="M6 9l6 6 6-6"/>', '#3A3C42', 16)}</button>` : ''}</span><span class="fdx-tx"><b>${N[k][0]}</b><small>${k === 'food' ? 'On while diet mode is on' : on ? N[k][1] : 'Off · in your profile menu'}</small></span><button role="switch" aria-checked="${on}" aria-label="${N[k][0]} in the tab bar"${k === 'food' ? ' aria-disabled="true"' : ''} onclick="fdTabToggle('${k}')" style="width:59px;height:44px;border:0;background:none;padding:0;display:grid;place-items:center;flex:none;cursor:pointer"><span style="width:51px;height:31px;border-radius:16px;background:${on ? '#34C759' : '#E5E5EA'};position:relative;display:block;opacity:${k === 'food' ? .55 : 1}"><i style="position:absolute;top:2px;${on ? 'right' : 'left'}:2px;width:27px;height:27px;border-radius:14px;background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.25)"></i></span></button></div>`; }).join('');
  const prev = ['summary', ...FDTSEL].map(k => ({ summary: 'Home', records: 'Lab', meds: 'Medicine', food: 'Food', cover: 'Insurance', visits: 'Visits' })[k]);
  let acc = ''; try { acc = localStorage.getItem('uh-fdacc') || '' } catch (_) {}
  const sw = [['', 'Follow my mode'], ['#2F5BFF', 'Blue'], ['#1A7F37', 'Green'], ['#C2410C', 'Orange'], ['#A33A63', 'Rose']].map(([c, n]) => `<button aria-pressed="${acc === c}" onclick="try{localStorage.setItem('uh-fdacc','${c}')}catch(_){};openYourTabs()" style="border:0;background:none;display:flex;flex-direction:column;align-items:center;gap:6px;cursor:pointer;font:inherit;min-width:0"><span style="width:40px;height:40px;border-radius:20px;background:${c || 'conic-gradient(#2F5BFF 0 25%,#1A7F37 0 50%,#C2410C 0 75%,#A33A63 0)'};${acc === c ? `box-shadow:0 0 0 3px #F2F2EF,0 0 0 5px ${c || '#111214'}` : ''}"></span><small style="font-size:11.5px;color:#3A3C42;text-align:center;line-height:1.2">${n}</small></button>`).join('');
  page('Your tabs', `<div class="fd">
  <div aria-label="Tab bar preview" style="display:flex;gap:8px;align-items:center"><div style="flex:1;min-width:0;height:52px;border-radius:26px;background:#fff;display:flex;align-items:center;justify-content:space-around;font-size:12px;color:#5C5E66;padding:0 6px">${prev.map((n, i) => `<span style="${i === 0 ? 'color:#111214;font-weight:600' : ''};white-space:nowrap">${n}</span>`).join('')}</div><span style="width:52px;height:52px;border-radius:26px;background:#E5323B;color:#fff;font-weight:800;font-size:13px;display:grid;place-items:center;flex:none">SOS</span></div>
  <div style="display:flex;justify-content:space-between;padding:0 4px;font-size:13px;font-weight:600;color:#5C5E66"><span>CHOOSE 4</span><span>${FDTSEL.length} of 4</span></div>
  <div class="fd-c fd-tl">${rows}</div>
  <p style="margin:-2px 4px 0;font-size:13px;color:#5C5E66;line-height:1.45">Home and SOS always stay. A tab you switch off is never lost: it stays in your profile menu. ${dOn ? 'Food stays while diet mode is on.' : 'Food appears when you turn on diet mode.'}</p>
  <div class="fd-sect">Food colour</div><div class="fd-c" style="display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:4px;justify-items:center">${sw}</div>
  <button class="fd-btn fdx-w" ${FDTSEL.length === 4 ? '' : 'disabled'} onclick="fdTabsSet(FDTSEL);FDTSEL=null;closeL();renderAll();toast('Saved')">Save</button>
  ${FDTSEL.length === 4 ? '' : '<p style="margin:-4px 0 0;text-align:center;font-size:13px;color:#5C5E66">Choose exactly four</p>'}</div>`, 'YOU');
}
function fdTabToggle(k) { if (k === 'food') { toast(fdDietOn() ? 'Food stays while diet mode is on' : 'Turn on diet mode to add Food'); return; } if (FDTSEL.includes(k)) FDTSEL = FDTSEL.filter(x => x !== k); else if (FDTSEL.length < 4) FDTSEL.push(k); else { toast('Switch one off first'); return; } hap(8); openYourTabs(); }
function fdTabMove(k, d) { const i = FDTSEL.indexOf(k), j = i + d; if (i < 0 || j < 0 || j > 3) return; [FDTSEL[i], FDTSEL[j]] = [FDTSEL[j], FDTSEL[i]]; openYourTabs(); }
/* the rows the app shows in its own settings and profile menu */
function foodYouRows() {
  const hidden = FDTABS.filter(k => k !== 'food' && !fdTabsHas(k)), N = { records: ['Lab', '#2F5BFF'], meds: ['Medicine', '#34C759'], food: ['Food', '#1A7F37'], cover: ['Insurance', '#1F7A4D'], visits: ['Appointments', '#FF9500'] };
  return yuRow(FDI.fork, '#1A7F37', 'Diet mode', fdDietOn() ? 'On' : 'Off', 'openDietMode()') + yuRow('<rect x="3" y="15" width="18" height="5" rx="2.5"/><path d="M7 11h10"/>', '#8E8E93', 'Your tabs', 'Choose four', 'openYourTabs()') +
    hidden.map(k => yuRow(k === 'food' ? FDI.fork : k === 'cover' ? '<path d="M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6z"/>' : FDI.chev, N[k][1], N[k][0], 'Not in your tab bar', `closeL();S.tab='${k}';S.sub=0;history.replaceState(null,'','/app/${k}');renderAll()`)).join('');
}
