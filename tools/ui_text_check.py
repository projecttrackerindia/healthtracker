"""Text layout check: open every main screen of /app on a phone, in English and Tamil, and report text that a person
could not read properly:

  overlap   two pieces of text drawn on top of each other ("SubchorionicComplete interval regression")
  touching  two labels on one line with no space between them ("MedicinesPregnancy")
  clipped   text cut off by its box with no "…" to say so
  offscreen text running past the edge of the screen (outside anything that scrolls sideways)

    python tools/ui_text_check.py http://localhost:8077 [out.json]

Runs against a local server started with OTP_DEMO=1, with a seeded family (long names, medicines, reports with long
results). It exists because the founder found these by eye on 13 Dec 2026, one screen recording at a time.
"""
from __future__ import annotations

import asyncio
import json
import sys
import uuid

from playwright.async_api import async_playwright

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import ui_sweep as U  # noqa: E402  (sign-up helper, screen list)

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8077").rstrip("/")
OUT = sys.argv[2] if len(sys.argv) > 2 else None
U.BASE = BASE
LANGS = ["en", "ta", "te"]
EXTRA = ["openReport", "openYou", "cfMenu", "cfAdd", "openDocSummary", "openAddFamily", "openFamilyList", "openTrends", "suShow"]

CHECK = r"""() => {
  const vw = innerWidth, out = [];
  const cs = e => getComputedStyle(e);
  const shown = e => { for (let x = e; x && x !== document.body; x = x.parentElement) { const c = cs(x); if (c.display === 'none' || c.visibility === 'hidden' || +c.opacity < 0.05) return false } return true };
  // only what is on top: an open sheet, else the top page, else the main screen
  const sheets = [...document.querySelectorAll('.sheetx')].filter(shown), pages = [...document.querySelectorAll('#layer .page:not(.pgghost)')].filter(shown);
  const root = sheets.length ? sheets[sheets.length - 1] : pages.length ? pages[pages.length - 1] : document.querySelector('#scroll') || document.body;
  const skip = e => e.closest('svg,canvas,script,style,noscript,.pgghost,#labels,.toast,[aria-hidden="true"],.sr,.vh') || (e.closest('details:not([open])') && !e.closest('summary'));
  // what part of a text box can actually be seen: clipped by every ancestor that hides overflow (an ellipsis line is fine)
  const clipOf = e => { let r = { left: -1e9, top: -1e9, right: 1e9, bottom: 1e9 }; for (let x = e; x && x !== document.body; x = x.parentElement) { const c = cs(x); if (/hidden|clip|auto|scroll/.test(c.overflowX + c.overflowY)) { const b = x.getBoundingClientRect(); r = { left: Math.max(r.left, b.left), top: Math.max(r.top, b.top), right: Math.min(r.right, b.right), bottom: Math.min(r.bottom, b.bottom) } } } return r };
  const boxes = [];
  for (const e of root.querySelectorAll('*')) {
    if (skip(e) || !shown(e)) continue;
    for (const n of e.childNodes) {
      if (n.nodeType !== 3 || !n.textContent.trim()) continue;
      const rg = document.createRange(); rg.selectNodeContents(n);
      const cl = clipOf(e);
      for (const r0 of rg.getClientRects()) { const r = { left: Math.max(r0.left, cl.left), top: Math.max(r0.top, cl.top), right: Math.min(r0.right, cl.right), bottom: Math.min(r0.bottom, cl.bottom) }; r.width = r.right - r.left; r.height = r.bottom - r.top; if (r.width > 3 && r.height > 6) boxes.push({ e, r, t: n.textContent.trim().replace(/\s+/g, ' ').slice(0, 48) }) }
    }
  }
  const path = e => { const p = []; for (let x = e; x && x !== root && p.length < 4; x = x.parentElement) p.unshift(x.tagName.toLowerCase() + (x.className && typeof x.className === 'string' ? '.' + x.className.trim().split(/\s+/).slice(0, 2).join('.') : '')); return p.join('>') };
  const related = (a, b) => a === b || a.contains(b) || b.contains(a);
  const hscroll = e => { for (let x = e.parentElement; x && x !== document.body; x = x.parentElement) { const c = cs(x); if (/auto|scroll/.test(c.overflowX) && x.scrollWidth > x.clientWidth + 2) return true } return false };
  const seen = new Set(), add = (kind, a, b) => { const k = kind + a.t + (b ? b.t : ''); if (seen.has(k)) return; seen.add(k); out.push({ kind, text: a.t, other: b ? b.t : '', where: path(a.e) }) };
  for (let i = 0; i < boxes.length; i++) {
    const a = boxes[i], ra = a.r;
    if (!hscroll(a.e) && (ra.right > vw + 1 || ra.left < -1)) add('offscreen', a);
    for (let j = i + 1; j < boxes.length; j++) {
      const b = boxes[j], rb = b.r;
      if (related(a.e, b.e)) continue;
      const ix = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left), iy = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
      const hmin = Math.min(ra.height, rb.height);
      if (ix > 2 && iy > hmin * 0.35) { add('overlap', a, b); continue }
      // same line, side by side, with (almost) no space between them
      if (iy > hmin * 0.6 && ix > -2.5 && ix <= 2) add('touching', a, b);
    }
  }
  // cut off with no ellipsis to say so
  for (const e of root.querySelectorAll('*')) {
    if (skip(e) || !shown(e)) continue;
    const c = cs(e);
    if (!/hidden|clip/.test(c.overflowX) || c.textOverflow === 'ellipsis') continue;
    if (e.scrollWidth > e.clientWidth + 2 && [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) && !hscroll(e))
      out.push({ kind: 'clipped', text: e.textContent.trim().replace(/\s+/g, ' ').slice(0, 48), other: '', where: path(e) });
  }
  return out;
}"""


async def seed(ctx) -> None:
    h = {"x-tht": "1", "content-type": "application/json"}
    me = (await (await ctx.request.get(BASE + "/api/v2/me", headers=h)).json())
    pid = (me.get("me") or (me.get("people") or [{}])[0].get("id"))
    if isinstance(pid, dict):
        pid = pid.get("id")
    post = lambda u, d: ctx.request.post(BASE + u, headers=h, data=d)  # noqa: E731
    await post("/api/v2/people", {"name": "Venkatalakshmi Subramanian", "dependent": True, "profile": {"sex": "female", "dob": "1956-03-01", "relation": "Mother"}})
    await post("/api/v2/people", {"name": "Kavin", "dependent": True, "profile": {"dob": "2019-02-01", "sex": "male", "relation": "Son"}})
    await post(f"/api/v2/people/{pid}/records", {"kind": "med", "data": {"name": "Hydroxyprogesterone caproate injection 250 mg", "dose": "1 injection", "times": ["08:00", "20:00"], "note": "After food"}})
    await post(f"/api/v2/people/{pid}/records", {"kind": "med", "data": {"name": "Metformin 500 mg", "dose": "1 tablet", "times": ["08:00"]}})
    f = [{"test": "HbA1c", "code": "hba1c", "value": "7.9", "unit": "%", "ref": "4.0 - 5.6", "flag": "high"},
         {"test": "LDL Cholesterol", "code": "ldl", "value": "148", "unit": "mg/dL", "ref": "0 - 100", "flag": "high"},
         {"test": "Subchorionic haemorrhage (SCH)", "value": "Complete interval regression", "flag": "normal", "ref": ""},
         {"test": "Gestational age by scan (SLIUG)", "value": "8 weeks 3 days", "flag": "normal", "ref": "Menstrual age 8 weeks 3 days"},
         {"test": "Thyroid Stimulating Hormone (TSH), ultrasensitive", "code": "tsh", "value": "3.1", "unit": "µIU/mL", "ref": "0.4 - 4.5", "flag": "normal"}]
    await post(f"/api/v2/people/{pid}/records", {"kind": "report", "day": "2026-01-10", "data": {"title": "Checkup", "lab": "Apollo", "findings": f[:2]}})
    await post(f"/api/v2/people/{pid}/records", {"kind": "report", "day": "2026-11-10", "data": {"title": "Obstetric scan and blood tests", "lab": "Sri Venkata Sai Diagnostics, Ongole",
               "doctor": "Dr. J.A. Chitra", "findings": f, "warnings": ["Two of your medicines contain the same pregnancy hormone. Ask your doctor if both are meant to be taken together.",
               "The timing for one medicine is written two different ways. Ask which one to follow."]}})


async def run() -> list[dict]:
    found: list[dict] = []
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for lang in LANGS:
            ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            await U.signed_in(ctx)
            await seed(ctx)
            pg = await ctx.new_page()
            await pg.add_init_script(f"try{{localStorage.setItem('uh-lang','{lang}')}}catch(_){{}}")
            screens = [("tab", t) for t in U.TABS] + [("fn", f) for f in list(U.OPENERS) + EXTRA if f]
            for typ, name in screens:
                try:
                    if typ == "tab":
                        await pg.goto(f"{BASE}/app/{name}", wait_until="load")
                    else:
                        await pg.goto(f"{BASE}/app", wait_until="load")
                        await pg.wait_for_timeout(800)
                        js = {"openReport": "(()=>{const p=P(),r=(REC[p.id]||[]).filter(x=>x.kind==='report').pop();if(!r)return false;openReport(r.id);return true})()",
                              "openTrends": "(()=>{if(typeof openTrend!=='function')return false;openTrend(P().id,'HbA1c');return true})()"}.get(name, f"typeof {name}==='function'&&({name}(),true)")
                        if not await pg.evaluate(js):
                            continue
                    await pg.wait_for_timeout(1700)
                    for x in await pg.evaluate(CHECK):
                        x.update(lang=lang, screen=name)
                        found.append(x)
                except Exception as e:  # a screen that fails to open is the sweep's job, not this one's
                    print("skip", lang, name, str(e)[:80], file=sys.stderr)
            await ctx.close()
        await b.close()
    return found


if __name__ == "__main__":
    res = asyncio.run(run())
    for x in res:
        print(f"{x['lang']} {x['screen']:<18} {x['kind']:<9} {x['text']!r:<50} {x['other']!r:<40} {x['where']}")
    print(f"{len(res)} problems")
    if OUT:
        json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1)
    sys.exit(1 if res else 0)
