"""Share with a doctor (a link that ends by itself) and the printable visit summary. One page, two doors."""
from __future__ import annotations

import datetime as _dt
import html
import os
import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import limit, need_user
from .db import get_db
from .family import decrypt
from .models import DoctorShare, HealthRecord, Person, User, now

r = APIRouter(prefix="/api/v2")
E = html.escape


def _origin(request: Request) -> str:
    o = (os.getenv("APP_ORIGIN") or "").split(",")[0].strip().rstrip("/")
    return o or f"{request.headers.get('x-forwarded-proto', request.url.scheme)}://{request.headers.get('x-forwarded-host') or request.headers.get('host')}"


def _fmt(d: str) -> str:
    try:
        return _dt.date.fromisoformat(d[:10]).strftime("%-d %b %Y")
    except Exception:
        return d or ""


def _ec(cs: list) -> str:
    c = (cs or [None])[0]
    if not c:
        return ""
    return " · ".join(x for x in (c.get("name"), c.get("relation"), c.get("phone")) if x)


# The tests a treating doctor looks for first, in the order they read them. Matched on the code the reader gave a value,
# or on the printed test name.
KEY_TESTS = [
    ("HbA1c", re.compile(r"(?i)^(hba1c)$|hba1c|glycated|glycosylated")),
    ("Fasting glucose", re.compile(r"(?i)^(glu|fbs|glucose_f)$|fasting (blood )?(sugar|glucose)|^fbs\b")),
    ("Post-meal glucose", re.compile(r"(?i)^(ppbs)$|post.?prandial|\bppbs\b")),
    ("LDL cholesterol", re.compile(r"(?i)^ldl$|\bldl\b")),
    ("HDL cholesterol", re.compile(r"(?i)^hdl$|\bhdl\b")),
    ("Triglycerides", re.compile(r"(?i)^tg$|triglycer")),
    ("Total cholesterol", re.compile(r"(?i)^(chol|tc)$|total cholesterol|^cholesterol")),
    ("TSH", re.compile(r"(?i)^tsh$|\btsh\b|thyroid stimulating")),
    ("T3", re.compile(r"(?i)^t3$|\b(free )?t3\b|triiodothyronine")),
    ("T4", re.compile(r"(?i)^t4$|\b(free )?t4\b|thyroxine")),
    ("Creatinine", re.compile(r"(?i)^(cr|creat)$|creatinine")),
    ("eGFR", re.compile(r"(?i)^egfr$|\begfr\b")),
    ("Haemoglobin", re.compile(r"(?i)^(hb|hgb)$|ha?emoglobin(?!.*a1c)")),
    ("Vitamin D", re.compile(r"(?i)^(vitd|vit_d)$|vitamin d|25.?oh")),
    ("Vitamin B12", re.compile(r"(?i)^(b12|vitb12)$|b.?12|cobalamin")),
]


def _num(v) -> float | None:
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _key_of(f: dict) -> str:
    code, name = str(f.get("code") or ""), str(f.get("test") or "")
    for label, rx in KEY_TESTS:
        if (code and rx.search(code)) or rx.search(name):
            return label
    return ""


def _spark(vals: list[float], lo: float | None, hi: float | None) -> str:
    """A small line of the last values, with the lab's normal band shaded: drawn here, so the page needs no script."""
    if len(vals) < 2:
        return ""
    W, H = 96, 26
    allv = vals + [x for x in (lo, hi) if x is not None]
    a, b = min(allv), max(allv)
    pad = (b - a or 1) * .15
    a, b = a - pad, b + pad
    y = lambda v: round(H - 3 - (v - a) / (b - a) * (H - 6), 1)
    x = lambda i: round(3 + i * (W - 6) / (len(vals) - 1), 1)
    band = f"<rect x='0' y='{y(hi)}' width='{W}' height='{max(1, y(lo) - y(hi))}' fill='#16A34A' opacity='.12'/>" if lo is not None and hi is not None else ""
    pts = " ".join(f"{x(i)},{y(v)}" for i, v in enumerate(vals))
    return (f"<svg class=sp width={W} height={H} viewBox='0 0 {W} {H}' aria-hidden=true>{band}<polyline points='{pts}' fill='none' stroke='#1D5BD8' stroke-width='1.8' stroke-linejoin='round'/>"
            f"<circle cx='{x(len(vals) - 1)}' cy='{y(vals[-1])}' r='2.6' fill='#1D5BD8'/></svg>")


def _range(ref: str) -> tuple[float | None, float | None]:
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)", ref or "")
    return (float(m.group(1)), float(m.group(2))) if m else (None, None)


def render(db: Session, p: Person, scope: dict, note: str) -> str:
    from .models import Appointment, Store
    from .people import profile, age
    pr = profile(p)
    recs = [x for x in db.scalars(select(HealthRecord).where(HealthRecord.person_id == p.id)) if x.kind in ("report", "med", "contact", "visitnote")]
    blobs = {x.id: (decrypt(x.blob) or {}) for x in recs}
    since = scope.get("since") or ""
    reports = sorted([x for x in recs if x.kind == "report" and (not scope.get("reports") or x.id in scope["reports"]) and (x.day or "") >= since], key=lambda x: x.day or "", reverse=True)
    full = scope.get("meds", True)
    meds = [blobs[x.id] for x in recs if x.kind == "med"] if full else []
    meds = [m for m in meds if m.get("active") is not False]
    # every numeric test across the chosen reports, oldest to newest
    trend: dict[str, list] = {}
    allrep = [x for x in recs if x.kind == "report"]
    want = {f.get("test") for x in reports for f in (blobs[x.id].get("findings") or [])}
    for x in sorted(allrep, key=lambda x: x.day or ""):
        for f in blobs[x.id].get("findings") or []:
            k = f.get("test") or ""
            if k and k in want:
                trend.setdefault(k, []).append((x.day, f.get("value"), f.get("unit") or "", f.get("flag") or "", f.get("ref") or "", _key_of(f)))
    flag = lambda f: {"high": "<b class=hi>High</b>", "low": "<b class=lo>Low</b>"}.get(f, "<span class=ok>In range</span>" if f == "normal" else "")

    # the important tests first: latest value, the one before, a trend arrow and a small line
    keyrows, seen, used = [], set(), set()
    order = {label: i for i, (label, _) in enumerate(KEY_TESTS)}
    for k, vs in sorted(((k, vs) for k, vs in trend.items() if vs[-1][5]), key=lambda kv: order.get(kv[1][-1][5], 99)):
        label = vs[-1][5]
        if label in seen:
            continue
        seen.add(label)
        used.add(k)
        nums = [(d, _num(v)) for d, v, *_ in vs if _num(v) is not None]
        last = vs[-1]
        arrow, prev = "", ""
        if len(nums) >= 2:
            a0, a1 = nums[-2][1], nums[-1][1]
            arrow = "<span class=ar title='Higher than last time'>↑</span>" if a1 > a0 else "<span class=ar title='Lower than last time'>↓</span>" if a1 < a0 else "<span class=ar title='Same as last time'>→</span>"
            prev = f"{' → '.join(E(str(v[1])) for v in vs[-4:])} <span class=m>(from {E(_fmt(vs[-4:][0][0]))})</span>"
        lo, hi = _range(last[4])
        keyrows.append(f"<tr><td><b>{E(label)}</b>{'' if k.strip().lower() == label.lower() else '<div class=m>' + E(k) + '</div>'}</td><td class=v>{E(str(last[1]))} <span class=m>{E(last[2])}</span> {arrow}</td><td>{flag(last[3])}</td>"
                       f"<td class=m>{prev or '—'}</td><td>{_spark([v for _, v in nums[-6:]], lo, hi)}</td><td class=m>{E(_fmt(last[0]))}{('<br>Range ' + E(last[4])) if last[4] else ''}</td></tr>")
    rest = "".join(f"<tr><td>{E(k)}</td><td>{' → '.join(E(str(v[1])) for v in vs[-4:])} {E(vs[-1][2])}</td><td>{flag(vs[-1][3])}</td><td class=m>{E(_fmt(vs[-1][0]))}</td></tr>"
                   for k, vs in trend.items() if k not in used)
    reps = "".join(f"<li><b>{E(blobs[x.id].get('title') or 'Report')}</b> · {E(_fmt(x.day))}{(' · ' + E(blobs[x.id].get('lab') or '')) if blobs[x.id].get('lab') else ''}<div class=m>{E((blobs[x.id].get('summary') or '')[:300])}</div></li>" for x in reports[:20])
    medl = "".join(f"<li><b>{E(m.get('name',''))}</b> {E(m.get('dose',''))} <span class=m>{E(', '.join(m.get('times') or []))}{(' · ' + E(m.get('note'))) if m.get('note') else ''}</span></li>" for m in meds)
    # recent visits: hospital visits booked through the app and the notes the family kept after a visit
    visits = []
    for a in db.scalars(select(Appointment).where(Appointment.member_id == p.id, Appointment.status.in_(("done", "confirmed"))).order_by(Appointment.created.desc()).limit(20)):
        d = a.slot_date or a.date or ""
        if not d or d < since or d > _dt.date.today().isoformat() or (a.status == "confirmed" and d >= _dt.date.today().isoformat()):
            continue
        st = db.get(Store, a.store_id)
        visits.append((d, f"<li><b>{E(a.doctor or 'Doctor visit')}</b>{(' · ' + E(st.name)) if st else ''} · {E(_fmt(d))}{('<div class=m>' + E(a.why[:160]) + '</div>') if a.why else ''}</li>"))
    if full:
        for x in recs:
            if x.kind != "visitnote" or (x.day or "") < since:
                continue
            b = blobs[x.id]
            visits.append((x.day or "", f"<li><b>{E(b.get('doctor') or 'Visit notes')}</b> · {E(_fmt(x.day or ''))}<div class=m>{E(str(b.get('note') or '')[:240])}{(' · follow-up ' + E(_fmt(b.get('follow')))) if b.get('follow') else ''}</div></li>"))
    visits.sort(key=lambda v: v[0], reverse=True)
    visl = "".join(v[1] for v in visits[:6])
    a = age(pr.get("dob", ""))
    from .people import contacts
    try:
        ec = _ec(contacts(db, p.id))
    except Exception:
        ec = ""
    hw = " · ".join(x for x in ((pr.get("height") and f"{E(str(pr.get('height')))} cm"), (pr.get("weight") and f"{E(str(pr.get('weight')))} kg")) if x) or "—"
    return f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><meta name=robots content=noindex>
<title>{E(p.name)} · health summary</title><style>body{{font-family:Inter,system-ui,sans-serif;color:#0B1220;background:#F1F3F7;margin:0;padding:20px}}main{{max-width:860px;margin:auto;background:#fff;border-radius:18px;padding:28px}}
h1{{font-size:26px;margin:0}}h2{{font-size:13px;letter-spacing:.06em;color:#646D7E;margin:24px 0 8px;text-transform:uppercase}}.m{{color:#646D7E;font-size:12.5px}}.id{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-top:14px}}
.id div{{background:#F3F5F9;border-radius:12px;padding:10px}}.id small{{display:block;color:#646D7E;font-size:11px}}.id .al{{background:#FFF1F0}}.id .al b{{color:#B42318}}table{{width:100%;border-collapse:collapse;font-size:14px}}td{{padding:8px 6px;border-bottom:1px solid #eee;vertical-align:middle}}td.v{{font-weight:700;white-space:nowrap}}
.hi{{color:#C4291C}}.lo{{color:#B35C00}}.ok{{color:#116634;font-size:12.5px}}.ar{{font-weight:700;color:#1D5BD8;margin-left:2px}}.sp{{display:block}}
ul{{padding-left:18px;margin:0}}li{{margin:6px 0}}.note{{font-size:12px;color:#646D7E;margin-top:22px}}.two{{display:grid;grid-template-columns:1fr 1fr;gap:0 28px}}
@media(max-width:620px){{.id{{grid-template-columns:1fr 1fr}}main{{padding:18px}}.two{{grid-template-columns:1fr}}td.hide{{display:none}}table{{font-size:13px}}}}
@media print{{@page{{margin:12mm}}body{{background:#fff;padding:0;font-size:12px}}main{{padding:0;max-width:none;border-radius:0}}.np{{display:none}}h2{{margin-top:14px}}td{{padding:4px}}tr,li{{break-inside:avoid}}}}</style>
<main><header style="display:flex;align-items:center;gap:10px;padding-bottom:14px;margin-bottom:16px;border-bottom:1px solid #EEE"><img src="/brand/png/user-icon-192.png" alt="" width=34 height=34 style="border-radius:9px"><div style="flex:1"><b style="font-size:17px;letter-spacing:-.2px">Urban Health</b><div class=m>Doctor summary · for the treating doctor</div></div><div class=m style="text-align:right">{E(note)}</div></header>
<div style="display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap"><div><h1>{E(p.name)}</h1><div class=m>{'Age ' + str(a) + ' · ' if a is not None else ''}{E((pr.get('sex') or '').title())}{(' · DOB ' + E(_fmt(pr.get('dob')))) if pr.get('dob') else ''}</div></div>
<div class=m style="text-align:right">Summary ID <b style="font-family:ui-monospace,Menlo,monospace;color:#0B1220">UH-{E(p.id[-8:].upper())}</b><br>{len(reports)} report{'s' if len(reports) != 1 else ''} · {len(meds)} medicine{'s' if len(meds) != 1 else ''}</div></div>
<div class=id><div><small>Blood group</small><b>{E(pr.get('blood') or '—')}</b></div><div class="{'al' if pr.get('allergies') else ''}"><small>Allergies</small><b>{E(pr.get('allergies') or 'None recorded')}</b></div><div><small>Conditions</small><b>{E(pr.get('conditions') or 'None recorded')}</b></div><div><small>Height · weight</small><b>{hw}</b></div></div>
{f"<h2>Key results · latest, history and trend</h2><table>{''.join(keyrows)}</table>" if keyrows else ''}
<div class=two><div>{f"<h2>Current medicines</h2><ul>{medl}</ul>" if medl else ''}</div><div>{f"<h2>Recent visits</h2><ul>{visl}</ul>" if visl else ''}</div></div>
{f"<h2>Other results</h2><table>{rest}</table>" if rest else ''}{f"<h2>Reports</h2><ul>{reps}</ul>" if reps else ''}
{f"<h2>Emergency contact</h2><p>{E(ec)}</p>" if ec else ''}
<p class=note>Values as read from the reports the family uploaded; please confirm against the originals. Arrows compare the latest value with the one before it. This page is not a diagnosis.<br>Generated by Urban Health (urbanhealth.in) on {_dt.date.today().strftime('%-d %b %Y')} · shared by the patient's family through a private link that expires on its own.</p>
<p class=np><button onclick=print() style='font:600 15px Inter,system-ui;padding:12px 18px;border-radius:12px;border:0;background:#1D5BD8;color:#fff'>Print or save as PDF</button></p></main></html>"""


class ShareIn(BaseModel):
    hours: int = 24
    reports: list[str] = []
    meds: bool = True
    months: int = 6


@r.post("/people/{pid}/doctor-share")
def make(pid: str, body: ShareIn, request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    from .people import person_or_404
    limit(request, "dshare", 20, 3600)
    p, a = person_or_404(db, u, pid)
    if not a.writer:
        raise HTTPException(403, "Only they can share their records")
    since = (_dt.date.today() - _dt.timedelta(days=31 * max(1, min(60, body.months)))).isoformat()
    s = DoctorShare(token=secrets.token_urlsafe(24), person_id=p.id, by_user=u.id, scope={"reports": body.reports[:50], "meds": body.meds, "since": since}, expires=now() + max(1, min(168, body.hours)) * 3600)
    db.add(s)
    db.commit()
    return {"url": f"{_origin(request)}/dr/{s.token}", "expires": s.expires, "token": s.token[:8]}


@r.get("/people/{pid}/doctor-shares")
def mine(pid: str, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    from .people import person_or_404
    p, a = person_or_404(db, u, pid)
    if not a.writer:
        raise HTTPException(403, "Only they can see this")
    return [{"ref": s.token[:8], "expires": s.expires, "views": s.views, "created": s.created} for s in db.scalars(select(DoctorShare).where(DoctorShare.person_id == p.id, DoctorShare.revoked == False, DoctorShare.expires > now()))]  # noqa: E712


@r.delete("/doctor-shares/{ref}")
def revoke(ref: str, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    from .people import person_or_404
    s = db.scalar(select(DoctorShare).where(DoctorShare.token.like(re.sub(r"[^\w-]", "", ref)[:8] + "%"))) if len(ref) >= 6 else None
    if not s:
        raise HTTPException(404, "Not found")
    p, a = person_or_404(db, u, s.person_id)
    if not a.writer:
        raise HTTPException(403, "Not yours")
    s.revoked = True
    db.commit()
    return {"ok": True}


@r.get("/people/{pid}/summary", response_class=HTMLResponse)
def summary(pid: str, months: int = 6, print: int = 0, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):  # noqa: A002
    from .people import person_or_404
    p, a = person_or_404(db, u, pid)
    if not a.can("summary"):
        raise HTTPException(403, "Not shared with you")
    since = (_dt.date.today() - _dt.timedelta(days=31 * max(1, min(60, months)))).isoformat()
    page = render(db, p, {"since": since, "meds": a.can("all")}, f"Visit summary · last {months} months")
    if print:   # opened from the app's "Print or save PDF": the print dialog comes up by itself
        page = page.replace("</main></html>", "</main><script>addEventListener('load',()=>setTimeout(()=>print(),350))</script></html>")
    return HTMLResponse(page, headers={"Cache-Control": "no-store"})


def public(token: str, db: Session) -> Response:
    s = db.get(DoctorShare, token)
    if not s or s.revoked or s.expires < now():
        return HTMLResponse("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Link ended</title><body style='font-family:system-ui;padding:40px;max-width:520px;margin:auto'><h2>This link has ended</h2><p>The person who shared it can send a new one from Urban Health.</p>", status_code=404)
    p = db.get(Person, s.person_id)
    if not p or p.removed:
        return HTMLResponse("Not found", status_code=404)
    s.views += 1
    db.commit()
    until = _dt.datetime.fromtimestamp(s.expires, _dt.timezone(_dt.timedelta(hours=5, minutes=30))).strftime("%-d %b, %-I:%M %p")
    return HTMLResponse(render(db, p, s.scope or {}, f"Shared with you for medical care · link ends {until} · please do not forward"), headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex", "Referrer-Policy": "no-referrer"})


@r.get("/doctor-shares/{ref}/qr.svg")
def share_qr(ref: str, request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    """The QR for a share link, drawn here so the link never goes to an outside service."""
    import io

    import qrcode
    import qrcode.image.svg
    from .people import person_or_404
    s = db.scalar(select(DoctorShare).where(DoctorShare.token.like(re.sub(r"[^\w-]", "", ref)[:8] + "%"))) if len(ref) >= 6 else None
    if not s or s.revoked or s.expires < now():
        raise HTTPException(404, "Not found")
    p, a = person_or_404(db, u, s.person_id)
    if not a.writer:
        raise HTTPException(403, "Not yours")
    b = io.BytesIO()
    qrcode.make(f"{_origin(request)}/dr/{s.token}", image_factory=qrcode.image.svg.SvgPathImage, box_size=12, border=2).save(b)
    return Response(b.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "private, no-store"})
