"""Connected care (r178): one signed prescription, followed from the doctor to the pharmacy, the lab and back.

1. The family opens the doctor's signed prescription and chooses where: a pharmacy that has the medicines and a
   lab that does the tests. Both are ordinary orders, with the signed prescription attached as a digital file
   (erx_<token>), so the pharmacy sees who signed it and the registration number instead of a photo to read.
2. A lab booking made from that prescription carries the doctor's name onto the lab's visit. When the lab signs a
   critical value, the doctor's clinic gets an alert on its Today page (and by email), with the patient's own
   number and the lab's to call.
3. The family sees one tracker for the prescription, and exactly who can see what: the doctor until the next
   visit, the pharmacy for that order only, the lab for those tests only.
"""
from __future__ import annotations

import math
import re
from datetime import date

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from .db import get_db
from .models import (CareAlert, CatalogMed, Household, LabTest, LabVisit, Order, PartnerUser, Store, StoreItem, Token, VisitRx, now)
from .partner import me

r = APIRouter(prefix="/api/v1")
pr = APIRouter(prefix="/api/partner")

PER_DAY = {"od": 1, "bd": 2, "tds": 3, "qid": 4, "hs": 1, "sos": 0, "weekly": 1 / 7}


def _km(a, b, c, d) -> float | None:
    if None in (a, b, c, d):
        return None
    p = math.pi / 180
    x = 0.5 - math.cos((c - a) * p) / 2 + math.cos(a * p) * math.cos(c * p) * (1 - math.cos((d - b) * p)) / 2
    return round(12742 * math.asin(math.sqrt(x)), 1)


def _days(s: str) -> int:
    m = re.search(r"(\d+)\s*(day|week|month|d|w|m)", (s or "").lower())
    if not m:
        return 0
    n, u = int(m.group(1)), m.group(2)[0]
    return n * (30 if u == "m" else 7 if u == "w" else 1)


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower().split(" ")[0])


def _match_item(it: dict, inv: list[StoreItem]) -> StoreItem | None:
    k, st = _key(it.get("name", "")), re.sub(r"\D", "", it.get("strength", "") or it.get("name", ""))
    hits = [x for x in inv if _key(x.name) == k and x.stock > 0]
    if st:
        hits = [x for x in hits if st in re.sub(r"\D", " ", x.name).split()] or hits
    return hits[0] if hits else None


def _qty(it: dict, pack: int = 10) -> int:
    """Packs for the whole course: 1-0-1 for 90 days of a strip of 10 is 18 strips. One pack when it can't be told."""
    d, f = _days(it.get("duration", "")), PER_DAY.get(it.get("frequency", ""), 1)
    return max(1, min(20, math.ceil(d * f / max(1, pack)))) if d and f else 1


def _pack(form: str) -> int:
    m = re.search(r"(?:strip|pack|box|bottle)\s+of\s+(\d+)", (form or "").lower())
    n = int(m.group(1)) if m else 10
    return n if 1 < n <= 100 else 10


def erx_of(db: Session, o: Order) -> VisitRx | None:
    for f in (o.rx_files or []):
        if str(f).startswith("erx_"):
            row = db.get(VisitRx, str(f)[4:])
            if row and row.household_id == o.household_id:
                return row
    return None


def erx_json(db: Session, o: Order) -> dict | None:
    row = erx_of(db, o)
    if not row:
        return None
    rx, d, c = row.rx or {}, db.get(PartnerUser, row.doctor_id), db.get(Store, row.store_id)
    return {"doctor": rx.get("doctor") or (d.name if d else ""), "regNo": rx.get("regNo") or (d.reg_no if d else ""),
            "clinic": c.name if c else rx.get("store", ""), "area": (c.area or c.city) if c else "", "t": row.t,
            "items": rx.get("items", []), "tests": rx.get("tests", []), "verified": bool(d and d.verified),
            "changed": rx.get("changedAt"), "was": rx.get("was", [])}


def _row(db: Session, tid: str, key: str | None) -> tuple[Household, VisitRx]:
    from .queue import household
    h = household(db, key)
    row = db.get(VisitRx, tid)
    if not row or row.household_id != h.id:
        raise HTTPException(404, "Prescription not found.")
    return h, row


@r.get("/rx/visit/{tid}/where")
def where(tid: str, lat: float | None = None, lng: float | None = None, db: Session = Depends(get_db, scope="function"),
          x_dokko_key: str | None = Header(None)):
    h, row = _row(db, tid, x_dokko_key)
    rx = row.rx or {}
    lat, lng = (lat, lng) if lat is not None else (h.lat, h.lng)
    items, tests = rx.get("items", []), rx.get("tests", [])
    ph, lb = [], []
    _tk = db.get(Token, tid)
    from .campus import in_house as _ih
    home_ids = {x.id for x in (_ih(db, _tk.store_id, "pharmacy"), _ih(db, _tk.store_id, "lab")) if x} if _tk is not None else set()
    for s in db.scalars(select(Store).where(Store.kind == "pharmacy", Store.active == True, Store.verified == True)).all():
        km = _km(lat, lng, s.lat, s.lng)
        if km is not None and km > 15 and s.id not in home_ids:
            continue
        inv = db.scalars(select(StoreItem).where(StoreItem.store_id == s.id)).all()
        forms = {m.sku: m.form for m in db.scalars(select(CatalogMed).where(CatalogMed.sku.in_([x.sku for x in inv]))).all()}
        lines = []
        for it in items:
            m = _match_item(it, inv)
            if m:
                lines.append({"sku": m.sku, "name": m.name, "qty": _qty(it, _pack(forms.get(m.sku, ""))), "price": m.price, "for": it.get("name")})
        if lines:
            ph.append({"id": s.id, "name": s.name, "area": s.area or s.city, "km": km, "lat": s.lat, "lng": s.lng, "have": len(lines), "need": len(items),
                       "total": sum(l["price"] * l["qty"] for l in lines), "delivery": bool(s.delivery), "eta": s.eta_min, "lines": lines})
    if tests:
        for s in db.scalars(select(Store).where(Store.kind == "lab", Store.active == True, Store.verified == True)).all():
            km = _km(lat, lng, s.lat, s.lng)
            if km is not None and km > 15 and s.id not in home_ids:
                continue
            have = db.scalars(select(LabTest).where(LabTest.store_id == s.id)).all()
            codes = []
            for t in tests:
                hit = next((x for x in have if (t.get("code") and x.code == t["code"]) or x.name.lower() == (t.get("name") or "").lower()), None)
                if hit:
                    codes.append({"code": hit.code, "name": hit.name, "price": hit.price})
            if codes:
                slot = ""
                if s.home_collection:
                    from .booking import booked, cap, slot_time
                    from .routes import _slots
                    c = cap(s)
                    slot = next((x for x in _slots() if booked(db, s, x) < c and (slot_time(x) or 0) >= now() + 3600), "")
                lb.append({"id": s.id, "name": s.name, "area": s.area or s.city, "km": km, "lat": s.lat, "lng": s.lng, "have": len(codes), "need": len(tests),
                           "total": sum(c["price"] for c in codes), "home": bool(s.home_collection), "fee": s.collection_fee if s.home_collection else 0, "slot": slot, "codes": codes})
    # The hospital's own pharmacy and lab (api/campus.py) are marked, and shown first when they have what is needed:
    # the family is standing in that hospital. They still choose; nothing is sent anywhere without their tap.
    tok = db.get(Token, tid)
    if tok is not None:
        from .campus import in_house
        for rows, kind in ((ph, "pharmacy"), (lb, "lab")):
            home = in_house(db, tok.store_id, kind)
            for x in rows:
                x["inHouse"] = bool(home and x["id"] == home.id)
    key = lambda x: (not x.get("inHouse"), -x["have"], x["km"] if x["km"] is not None else 99, x["total"])
    return {"pharmacies": sorted(ph, key=key)[:3], "labs": sorted(lb, key=key)[:3], "sent": rx.get("sent") or {},
            "tests": tests, "items": len(items)}


class SendIn(BaseModel):
    pharmacy: str = ""
    lab: str = ""
    slot: str = ""
    addr: dict | None = None
    address: str = ""
    payment: str = "cod"
    lat: float | None = None
    lng: float | None = None


@r.post("/rx/visit/{tid}/send")
def send(tid: str, body: SendIn, request: Request, db: Session = Depends(get_db, scope="function"),
         x_dokko_key: str | None = Header(None)):
    from .routes import OrderReq, create_order
    h, row = _row(db, tid, x_dokko_key)
    if not body.pharmacy and not body.lab:
        raise HTTPException(400, "Choose a pharmacy, a lab, or both.")
    w = where(tid, body.lat, body.lng, db, x_dokko_key)
    rx = dict(row.rx or {})
    sent = dict(rx.get("sent") or {})
    tk = db.get(Token, tid)
    member = (tk.member if tk else "")[:80]
    out = {}
    if body.pharmacy:
        p = next((x for x in w["pharmacies"] if x["id"] == body.pharmacy), None)
        if not p:
            raise HTTPException(400, "That pharmacy doesn't have these medicines now. Choose another.")
        o = create_order(OrderReq(store=p["id"], kind="medicine", items=[{"sku": l["sku"], "qty": l["qty"], "rx": True} for l in p["lines"]],
                                  rxShared=True, rxDocs=[f"erx_{tid}"], memberId=row.member_id or "", member=member, payment=body.payment,
                                  addr=body.addr, address=body.address, lat=body.lat, lng=body.lng), request, db, x_dokko_key)
        sent["pharmacy"] = out["pharmacy"] = o["id"]
    if body.lab:
        lb = next((x for x in w["labs"] if x["id"] == body.lab), None)
        if not lb:
            raise HTTPException(400, "That lab doesn't do these tests. Choose another.")
        o = create_order(OrderReq(store=lb["id"], kind="lab", items=[{"code": c["code"]} for c in lb["codes"]], rxShared=True,
                                  rxDocs=[f"erx_{tid}"], memberId=row.member_id or "", member=member, payment=body.payment,
                                  slot=body.slot, addr=body.addr, address=body.address, lat=body.lat, lng=body.lng), request, db, x_dokko_key)
        sent["lab"] = out["lab"] = o["id"]
    rx["sent"] = sent
    row.rx = rx
    flag_modified(row, "rx")
    return {"sent": out}


@r.get("/rx/visit/{tid}/track")
def track(tid: str, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    from .routes import order_json
    h, row = _row(db, tid, x_dokko_key)
    rx = row.rx or {}
    sent = rx.get("sent") or {}
    clinic, doc = db.get(Store, row.store_id), db.get(PartnerUser, row.doctor_id)
    po = db.get(Order, sent["pharmacy"]) if sent.get("pharmacy") else None
    lo = db.get(Order, sent["lab"]) if sent.get("lab") else None
    alert = db.scalar(select(CareAlert).where(CareAlert.token_id == tid, CareAlert.kind == "critical").order_by(CareAlert.t.desc()).limit(1))
    steps = [{"k": "signed", "title": "Prescription changed" if rx.get("changedAt") else "Prescription signed",
              "sub": f"Dr {rx.get('doctor', '')}" + (" · use the new one; ask your pharmacist about what changed" if rx.get("changedAt") else ""), "t": row.t, "done": True}]
    if po:
        oj = order_json(po)
        steps.append({"k": "meds", "title": "Medicines " + ("delivered" if po.status in ("delivered", "done") else oj["steps"][max(0, oj["step"])].lower() if oj["step"] >= 0 else "cancelled"),
                      "sub": po.store.name if po.store else "", "done": po.status in ("delivered", "done"), "order": po.id})
    if lo:
        oj = order_json(lo)
        ready = lo.status in ("ready", "done")
        steps.append({"k": "tests", "title": "Report ready" if ready else "Tests " + (oj["steps"][max(0, oj["step"])].lower() if oj["step"] >= 0 else "cancelled"),
                      "sub": (lo.store.name if lo.store else "") + (" · sent to Dr " + rx.get("doctor", "") if ready and not rx.get("docStopped") else ""), "done": ready, "order": lo.id})
    if rx.get("nextVisit"):
        steps.append({"k": "visit", "title": f"Visit Dr {rx.get('doctor', '')}", "sub": date.fromisoformat(rx["nextVisit"]).strftime("%-d %b") + (" · they may call you sooner" if alert else ""), "done": False})
    who = [{"name": f"Dr {rx.get('doctor', '')}", "who": "doctor", "stopped": bool(rx.get("docStopped")),
            "what": "stopped · reports don’t go to them" if rx.get("docStopped") else ("until " + date.fromisoformat(rx["nextVisit"]).strftime("%-d %b") if rx.get("nextVisit") else "this prescription")}]
    if po and po.store:
        who.append({"name": po.store.name, "what": "this order only"})
    if lo and lo.store:
        who.append({"name": lo.store.name, "what": "these tests only"})
    return {"steps": steps, "who": who, "alert": {"t": alert.t, "doctor": rx.get("doctor", "")} if alert else None,
            "clinic": clinic.name if clinic else "", "doctorPhone": "", "sent": sent}


# ---- lab: bookings made from an app (with or without a prescription) become visits to enter results on --------------
@pr.get("/lab/bookings")
def lab_bookings(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    from .labdesk import _lab
    s = _lab(db, u)
    taken = {v for v in db.scalars(select(LabVisit.order_id).where(LabVisit.store_id == s.id, LabVisit.order_id != "")).all()}
    rows = db.scalars(select(Order).where(Order.store_id == s.id, Order.kind == "lab", Order.status.notin_(("cancelled", "ready", "done", "placed")))
                      .order_by(Order.created.desc()).limit(40)).all()
    out = []
    for o in rows:
        if o.id in taken:
            continue
        e = erx_json(db, o)
        out.append({"id": o.id, "member": o.member or "Patient", "tests": [i.get("name") for i in o.items], "slot": o.slot,
                    "collected": bool(o.done_at), "doctor": e["doctor"] if e else "", "status": o.status})
    return {"bookings": out}


@pr.post("/lab/bookings/{oid}/visit")
def lab_booking_visit(oid: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    from .labdesk import _lab, tube_of, visit_json
    s = _lab(db, u)
    o = db.get(Order, oid)
    if not o or o.store_id != s.id or o.kind != "lab":
        raise HTTPException(404, "Booking not found.")
    v = db.scalar(select(LabVisit).where(LabVisit.store_id == s.id, LabVisit.order_id == o.id))
    if not v:
        from sqlalchemy import func
        day = date.today().strftime("%y%m%d")
        n = (db.scalar(select(func.count()).select_from(LabVisit).where(LabVisit.store_id == s.id, LabVisit.no.like(f"{day}%"))) or 0) + 1
        e = erx_json(db, o)
        v = LabVisit(store_id=s.id, no=f"{day}{n:03d}", order_id=o.id, household_id=o.household_id,
                     referred=(f"Dr {e['doctor']}" if e else "")[:120], patient={"name": o.member or "Patient", "age": 0, "sex": ""},
                     tests=[{"code": i.get("code"), "name": i.get("name"), "price": i.get("price", 0), "tube": tube_of(i.get("code") or "")} for i in o.items],
                     total=o.total, pay="app", send_app=True, by=u.id, status="collected" if o.done_at else "registered", collected_at=o.done_at)
        db.add(v)
        db.flush()
    return {"visit": visit_json(db, v)}


def critical_to_doctor(db: Session, lab: Store, v: LabVisit, crit: list[dict], signer: PartnerUser) -> None:
    """Called by the lab when it signs a report on a booking made from a doctor's prescription: the report goes to that
    doctor; a critical value also raises an alert (and, unopened for 15 minutes, the desk)."""
    if not v.order_id:
        return
    o = db.get(Order, v.order_id)
    row = erx_of(db, o) if o else None
    if not row or (row.rx or {}).get("docStopped"):
        return
    if not crit:
        db.add(CareAlert(kind="report", store_id=row.store_id, doctor_id=row.doctor_id, token_id=row.token_id, household_id=row.household_id,
                         member=(o.member or "")[:80], lab_id=lab.id, visit_id=v.id, values=[], note=f"Signed by {signer.name}" if signer.name else ""))
        return
    called = (v.checks or {}).get("called") or {}
    a = CareAlert(kind="critical", store_id=row.store_id, doctor_id=row.doctor_id, token_id=row.token_id, household_id=row.household_id,
                  member=(o.member or "")[:80], lab_id=lab.id, visit_id=v.id,
                  values=[{"name": x["name"], "v": x["v"], "unit": x.get("unit", ""), "ref": x.get("ref", ""), "last": x.get("last")} for x in crit],
                  note=f"{lab.name} called {called.get('note', 'the doctor')}" + (f" · signed by {signer.name}" if signer.name else ""))
    db.add(a)
    try:
        from .partner import alert_store
        alert_store(db, row.store_id, f"Critical result · {o.member or 'your patient'}",
                    f"{lab.name} signed a critical result for {o.member or 'your patient'}: " + ", ".join(f"{x['name']} {x['v']:g} {x.get('unit', '')}" for x in crit)
                    + ".\nOpen Today in the partner portal to call the patient or the lab.")
    except Exception as e:
        print("[carelink] alert failed:", str(e)[:120], flush=True)


def _phone(db: Session, hid: str, h: Household | None) -> str:
    if h and h.phone:
        return h.phone
    from .models import User
    u = db.scalar(select(User).where(User.household_id == hid, User.phone.is_not(None)).order_by(User.id).limit(1))
    return (u.phone or "") if u else ""


# ---- clinic: critical results waiting for the doctor ----------------------------------------------------------------
ESCALATE = 15 * 60


def escalate(db: Session) -> int:
    """Every minute (reminders tick): a critical result the doctor hasn't opened in 15 minutes goes to the clinic desk."""
    n = 0
    rows = db.scalars(select(CareAlert).where(CareAlert.kind == "critical", CareAlert.seen_at.is_(None), CareAlert.closed_at.is_(None), CareAlert.escalated_at.is_(None),
                                              CareAlert.t <= now() - ESCALATE)).all()
    for a in rows:
        a.escalated_at = now()
        d = db.get(PartnerUser, a.doctor_id)
        try:
            from .partner import alert_store
            alert_store(db, a.store_id, f"Critical result not opened · {a.member or 'patient'}",
                        f"Dr {d.name if d else ''} hasn't opened a critical result for {a.member or 'a patient'} in 15 minutes: "
                        + ", ".join(f"{x['name']} {x['v']:g} {x.get('unit', '')}" for x in a.values)
                        + ".\nPlease reach the doctor, or open Today in the partner portal to call the patient.")
        except Exception as e:
            print("[carelink] escalate failed:", str(e)[:120], flush=True)
        n += 1
    return n


@pr.get("/clinic/alerts")
def clinic_alerts(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    q = select(CareAlert).where(CareAlert.store_id == u.store_id, CareAlert.kind == "critical", CareAlert.closed_at.is_(None))
    if u.role == "doctor":
        q = q.where(CareAlert.doctor_id == u.id)
    else:   # the desk sees a critical result once the doctor has let it sit for 15 minutes unopened
        q = q.where((CareAlert.escalated_at.is_not(None)) | ((CareAlert.seen_at.is_(None)) & (CareAlert.t <= now() - ESCALATE)))
    out = []
    for a in db.scalars(q.order_by(CareAlert.t.desc()).limit(10)).all():
        lab, h, row = db.get(Store, a.lab_id), db.get(Household, a.household_id), db.get(VisitRx, a.token_id)
        d = db.get(PartnerUser, a.doctor_id)
        out.append({"id": a.id, "member": a.member, "values": a.values, "note": a.note, "t": a.t, "seen": a.seen_at,
                    "lab": lab.name if lab else "", "labPhone": lab.phone if lab else "", "phone": _phone(db, a.household_id, h),
                    "doctor": d.name if d else "", "token": a.token_id, "mine": a.doctor_id == u.id, "escalated": bool(a.escalated_at) and not a.seen_at, "meds": [i["name"] for i in ((row.rx or {}).get("items") or [])] if row else []})
    return {"alerts": out}


@pr.post("/clinic/alerts/{aid}/{what}")
def clinic_alert_mark(aid: str, what: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    a = db.get(CareAlert, aid)
    if not a or a.store_id != u.store_id or (u.role == "doctor" and a.doctor_id != u.id):
        raise HTTPException(404)
    if what == "seen":
        if a.doctor_id == u.id:
            a.seen_at = a.seen_at or now()
    elif what == "close":
        a.seen_at, a.closed_at = a.seen_at or now(), now()
    else:
        raise HTTPException(400)
    return {"ok": True}


# ---- clinic: normal reports on tests the doctor asked for -------------------------------------------------------------
@pr.get("/clinic/reports")
def clinic_reports(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    q = select(CareAlert).where(CareAlert.store_id == u.store_id, CareAlert.t >= now() - 14 * 86400)   # a handled critical result stays a report
    if u.role == "doctor":
        q = q.where(CareAlert.doctor_id == u.id)
    out = []
    for a in db.scalars(q.order_by(CareAlert.t.desc()).limit(12)).all():
        if (getattr(db.get(VisitRx, a.token_id), "rx", None) or {}).get("docStopped"):
            continue
        lab, v = db.get(Store, a.lab_id), db.get(LabVisit, a.visit_id)
        out.append({"id": a.id, "member": a.member, "lab": lab.name if lab else "", "t": a.t, "kind": a.kind,
                    "tests": [t.get("name") for t in (v.tests or [])] if v else [], "seen": bool(a.seen_at)})
    return {"reports": out}


@pr.get("/clinic/reports/{aid}.pdf")
def clinic_report_pdf(aid: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    from fastapi import Response
    from .labdesk import _pdf, _ranges, visit_json
    a = db.get(CareAlert, aid)
    if not a or a.store_id != u.store_id or (u.role == "doctor" and a.doctor_id != u.id):
        raise HTTPException(404)
    v, lab = db.get(LabVisit, a.visit_id), db.get(Store, a.lab_id)
    if (getattr(db.get(VisitRx, a.token_id), "rx", None) or {}).get("docStopped"):
        raise HTTPException(404, "The family stopped sharing this with the doctor.")
    if not v or not lab or v.status != "signed":
        raise HTTPException(404)
    signer = db.get(PartnerUser, v.signed_by)
    j = visit_json(db, v, _ranges(db, lab.id), {})
    data = _pdf(lab, v, j["rows"], (signer.name if signer else "Pathologist") + (f", Reg. {signer.reg_no}" if signer and signer.reg_no else ""))
    if u.role == "doctor" and a.kind == "report" and not a.seen_at:
        a.seen_at = now()
    return Response(data, media_type="application/pdf", headers={"content-disposition": f'inline; filename="{v.no}.pdf"', "Cache-Control": "private, no-store"})


class ShareDocIn(BaseModel):
    doctor: bool


@r.post("/rx/visit/{tid}/share")
def share_doctor(tid: str, body: ShareDocIn, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    """The family decides whether this prescription's reports keep going to the doctor who wrote it."""
    h, row = _row(db, tid, x_dokko_key)
    rx = dict(row.rx or {})
    if body.doctor:
        rx.pop("docStopped", None)
    else:
        rx["docStopped"] = now()
    row.rx = rx
    flag_modified(row, "rx")
    return {"doctor": body.doctor}
