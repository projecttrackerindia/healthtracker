"""Hospital campus (13 Dec 2026): a hospital with its own pharmacy and lab, run as one business.

Many Indian hospitals have a pharmacy at the gate and a lab on the ground floor, owned by the hospital. Until now each
had to sign up as a separate partner with its own email. Here:

* The hospital's owner adds an in-house pharmacy or lab in one step. The unit is a real store of its own (its own drug
  licence or lab registration, stock, tests, staff and ledger), linked to the hospital by profile["campus"]. It stays
  hidden from families until it passes the same checks as any pharmacy or lab.
* Hosting: the hospital's plan covers its in-house units. One subscription, no extra branch fee (api/saas.row_for).
* The owner moves between units with one sign-in (switch) and sees the whole campus on one page: today's visits,
  samples, sales and money per unit.
* One bill for a patient: the consult, the tests and the medicines bought at the hospital that day, with what is
  still due, on one sheet. Each unit's ledger keeps its own lines, so GST and payouts stay per licence.
* Team scorecard: for every doctor, technician, pharmacist and desk person, what they did over a period, from
  records the portal already keeps. Never a figure it cannot see.
* Cashless cover: the insurers and government schemes the hospital accepts, so families with that card are shown
  hospitals near them that take it (api/schemes.network).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from .fieldcrypt import email_key
from .db import get_db
from .models import (Appointment, Audit, CounterBill, LabVisit, Order, PartnerUser, Store, Token, now)
from .partner import me, my_store, phone10
from .queue import IST

r = APIRouter(prefix="/api/partner")
UNIT_KINDS = {"pharmacy": "Pharmacy", "lab": "Lab"}


# ---- who belongs to a campus ----------------------------------------------------------------------------------------
def root_of(db: Session, s: Store) -> Store | None:
    """The hospital a store belongs to: itself for a hospital, the linked hospital for an in-house unit, else None."""
    cid = (s.profile or {}).get("campus")
    if cid:
        h = db.get(Store, cid)
        if h and h.kind == "hospital" and (h.owner_email or "").lower() == (s.owner_email or "").lower():
            return h
        return None
    return s if s.kind == "hospital" else None


def units(db: Session, root: Store) -> list[Store]:
    """The hospital first, then its in-house units. Same owner, linked by id: a store cannot join a campus by itself."""
    own = (root.owner_email or "").strip().lower()
    rows = db.scalars(select(Store).where(Store.owner_ix == email_key(own), Store.active == True)).all() if own else []  # noqa: E712
    out = [root] + [x for x in rows if x.id != root.id and (x.profile or {}).get("campus") == root.id]
    return out


def in_house(db: Session, store_id: str, kind: str) -> Store | None:
    """The verified in-house pharmacy or lab of the hospital a visit happened at, for the prescription screen."""
    h = db.get(Store, store_id) if store_id else None
    if not h or h.kind != "hospital":
        return None
    return next((x for x in units(db, h) if x.kind == kind and x.verified and x.active), None)


def _owner(u: PartnerUser) -> None:
    if u.role != "owner":
        raise HTTPException(403, "Only the owner can manage the hospital's units.")


def _day0() -> int:
    d = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(d.timestamp())


def _fee(db: Session, t: Token, fees: dict) -> int:
    if t.doctor_id not in fees:
        d = db.get(PartnerUser, t.doctor_id)
        fees[t.doctor_id] = int((d.fee if d else 0) or 0)
    return fees[t.doctor_id]


def _today(db: Session, s: Store, t0: int) -> dict:
    """What a unit did since midnight, from its own records."""
    if s.kind == "hospital":
        toks = db.scalars(select(Token).where(Token.store_id == s.id, Token.created >= t0)).all()
        fees: dict = {}
        seen = [t for t in toks if t.state == "done"]
        paid = sum(_fee(db, t, fees) for t in seen if t.paid)
        due = sum(_fee(db, t, fees) for t in seen if not t.paid)
        return {"label": "OP visits", "count": len(seen), "waiting": sum(1 for t in toks if t.state in ("waiting", "called", "in")),
                "collected": paid, "due": due}
    if s.kind == "lab":
        vs = db.scalars(select(LabVisit).where(LabVisit.store_id == s.id, LabVisit.t >= t0)).all()
        return {"label": "Patients", "count": len(vs), "waiting": sum(1 for v in vs if v.status in ("registered", "collected")),
                "collected": sum(int(v.total or 0) for v in vs), "due": 0}
    bills = db.scalars(select(CounterBill).where(CounterBill.store_id == s.id, CounterBill.t >= t0, CounterBill.cancelled == False)).all()  # noqa: E712
    orders = db.scalars(select(Order).where(Order.store_id == s.id, Order.created >= t0)).all()
    return {"label": "Bills", "count": len(bills) + len(orders), "waiting": sum(1 for o in orders if o.status in ("placed", "accepted", "packed")),
            "collected": sum(int(b.total or 0) for b in bills) + sum(int(o.total or 0) for o in orders if o.status == "delivered"), "due": 0}


def _unit_json(db: Session, x: Store, cur: Store, t0: int) -> dict:
    missing = []
    if x.kind != "hospital":
        if not (x.licence or "").strip():
            missing.append("drug licence number" if x.kind == "pharmacy" else "lab registration / NABL number")
        if not x.verified:
            missing.append("our check (we verify the licence before families see it)")
    return {"id": x.id, "kind": x.kind, "name": x.name, "current": x.id == cur.id, "verified": bool(x.verified), "live": bool(x.verified and x.active),
            "missing": missing, "today": _today(db, x, t0)}


@r.get("/campus")
def campus(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = my_store(db, u)
    root = root_of(db, s)
    if not root:
        return {"campus": False}
    if u.role not in ("owner", "manager"):
        raise HTTPException(403, "The hospital overview is for the owner and managers.")
    t0 = _day0()
    us = units(db, root)
    rows = [_unit_json(db, x, s, t0) for x in us]
    have = {x.kind for x in us}
    return {"campus": True, "hospital": {"id": root.id, "name": root.name}, "units": rows,
            "canAdd": [{"kind": k, "label": v} for k, v in UNIT_KINDS.items() if k not in have] if u.role == "owner" else [],
            "totals": {"collected": sum(x["today"]["collected"] for x in rows), "due": sum(x["today"]["due"] for x in rows)},
            "hosting": "Your hospital plan covers the in-house pharmacy and lab. There is no extra charge for them."}


class UnitIn(BaseModel):
    kind: str
    name: str = Field("", max_length=120)
    licence: str = Field("", max_length=64)
    phone: str = Field("", max_length=24)


@r.post("/campus/units")
def add_unit(b: UnitIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    _owner(u)
    s = my_store(db, u)
    root = root_of(db, s)
    if not root or root.id != s.id:
        raise HTTPException(400, "Add units from the hospital itself.")
    if b.kind not in UNIT_KINDS:
        raise HTTPException(400, "A unit is a pharmacy or a lab.")
    if any(x.kind == b.kind for x in units(db, root)):
        raise HTTPException(409, f"The hospital already has an in-house {b.kind}.")
    if not (root.owner_email or "").strip():
        raise HTTPException(400, "The hospital has no owner on record. Contact partner@urbanhealth.in.")
    name = (b.name or "").strip() or f"{root.name} {UNIT_KINDS[b.kind]}"
    x = Store(kind=b.kind, name=name[:120], brand=root.brand, address=root.address, area=root.area, city=root.city, pin=root.pin,
              lat=root.lat, lng=root.lng, phone=(b.phone or root.phone or "")[:24], hours=root.hours, open_24h=root.open_24h,
              licence=(b.licence or "").strip()[:64], gstin=root.gstin, verified=False, active=True, owner_email=root.owner_email,
              landmark=root.landmark, delivery=False, home_collection=False, step=1,
              profile={"campus": root.id, "inHouse": True})
    db.add(x)
    db.flush()
    db.add(Audit(who=u.email, what=f"campus.add {x.id}", detail=f"{b.kind} for {root.id}"))
    return {"ok": True, "unit": _unit_json(db, x, s, _day0()),
            "next": "Add the licence number and a photo of it from the unit's profile. Families see the unit once we have checked it."}


class SwitchIn(BaseModel):
    storeId: str


@r.post("/campus/switch")
def switch(b: SwitchIn, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """The owner works in another unit of the same hospital. Only the owner, only between units of one campus."""
    _owner(u)
    s = my_store(db, u)
    root = root_of(db, s)
    if not root:
        raise HTTPException(400, "This store is not part of a hospital.")
    target = next((x for x in units(db, root) if x.id == b.storeId), None)
    if not target:
        raise HTTPException(404, "That unit is not part of your hospital.")
    if target.id != s.id:
        u.store_id = target.id
        db.add(Audit(who=u.email, what=f"campus.switch {s.id}->{target.id}", detail=""))
    return {"ok": True, "store": {"id": target.id, "kind": target.kind, "name": target.name}}


# ---- one bill for a patient across the hospital ---------------------------------------------------------------------
@r.get("/campus/bill")
def bill(phone: str, day: str = "", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Consult, tests and medicines one patient had at this hospital on one day, with what is still due. Desk staff of
    any unit can print it; it reads only this campus's own records for that number."""
    s = my_store(db, u)
    root = root_of(db, s)
    if not root:
        raise HTTPException(400, "This store is not part of a hospital.")
    p = phone10(phone)
    if len(p) != 10:
        raise HTTPException(400, "Enter the patient's 10-digit mobile number.")
    try:
        d0 = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=IST) if day else datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    except ValueError:
        raise HTTPException(400, "Day must be YYYY-MM-DD.")
    lo, hi = int(d0.timestamp()), int((d0 + timedelta(days=1)).timestamp())
    sections, fees = [], {}
    for x in units(db, root):
        lines = []
        if x.kind == "hospital":
            for t in db.scalars(select(Token).where(Token.store_id == x.id, Token.created >= lo, Token.created < hi)).all():
                if phone10(t.phone) != p:
                    continue
                d = db.get(PartnerUser, t.doctor_id)
                fee = _fee(db, t, fees)
                lines.append({"what": f"Consultation · Dr {(d.name if d else '').strip() or 'doctor'}", "amount": fee,
                              "paid": bool(t.paid) or fee == 0, "how": t.paid or "", "ref": t.id, "state": t.state})
        elif x.kind == "lab":
            for v in db.scalars(select(LabVisit).where(LabVisit.store_id == x.id, LabVisit.t >= lo, LabVisit.t < hi)).all():
                if phone10(v.phone) != p:
                    continue
                names = ", ".join(str(t.get("name") or t.get("code") or "") for t in (v.tests or []))[:200]
                lines.append({"what": f"Lab tests · {names}", "amount": int(v.total or 0), "paid": True, "how": v.pay or "", "ref": v.id, "state": v.status})
        else:
            for c in db.scalars(select(CounterBill).where(CounterBill.store_id == x.id, CounterBill.t >= lo, CounterBill.t < hi,
                                                         CounterBill.cancelled == False)).all():  # noqa: E712
                if phone10(c.phone) != p:
                    continue
                n = len(c.lines or [])
                lines.append({"what": f"Medicines · bill {c.no} · {n} item{'s' if n != 1 else ''}", "amount": int(c.total or 0), "paid": True,
                              "how": c.pay or "", "ref": c.id, "state": "sold"})
        if lines:
            sections.append({"unit": x.name, "kind": x.kind, "gstin": x.gstin or "", "lines": lines, "total": sum(l["amount"] for l in lines)})
    total = sum(sec["total"] for sec in sections)
    due = sum(l["amount"] for sec in sections for l in sec["lines"] if not l["paid"])
    return {"hospital": root.name, "day": d0.strftime("%Y-%m-%d"), "phone": "•••• •• " + p[-4:], "sections": sections,
            "total": total, "paid": total - due, "due": due,
            "note": "Each unit's lines stay in its own books for GST. This sheet is a summary for the patient."}


# ---- team scorecard ----------------------------------------------------------------------------------------------------
ROLE = {"owner": "Owner", "manager": "Manager", "staff": "Desk", "doctor": "Doctor", "nurse": "Nurse", "pharmacist": "Pharmacist",
        "pathologist": "Pathologist", "tech": "Technician", "delivery": "Delivery"}


def _avg(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None and x >= 0]
    return round(sum(xs) / len(xs), 1) if xs else None


@r.get("/team/scorecard")
def scorecard(days: int = 30, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """What each person did over the last N days, from the visits, bills and ratings the portal records. Owners of a
    hospital see every unit; others see their own unit. Ratings are families' own stars from completed visits."""
    if u.role not in ("owner", "manager"):
        raise HTTPException(403, "The scorecard is for the owner and managers.")
    days = max(1, min(365, int(days or 30)))
    s = my_store(db, u)
    root = root_of(db, s)
    stores = units(db, root) if (root and u.role == "owner") else [s]
    ids = [x.id for x in stores]
    names = {x.id: x.name for x in stores}
    lo = now() - days * 86400
    people = db.scalars(select(PartnerUser).where(PartnerUser.store_id.in_(ids))).all()
    toks = db.scalars(select(Token).where(Token.store_id.in_(ids), Token.created >= lo)).all()
    appts = db.scalars(select(Appointment).where(Appointment.store_id.in_(ids), Appointment.created >= lo)).all()
    kind_of = {x.id: x.kind for x in stores}
    orders = db.scalars(select(Order).where(Order.store_id.in_(ids), Order.created >= lo)).all()
    bills = db.scalars(select(CounterBill).where(CounterBill.store_id.in_(ids), CounterBill.t >= lo, CounterBill.cancelled == False)).all()  # noqa: E712
    visits = db.scalars(select(LabVisit).where(LabVisit.store_id.in_(ids), LabVisit.t >= lo)).all()
    fees: dict = {}
    out = []
    for p in people:
        m: dict = {}
        if p.role == "doctor":
            mine = [t for t in toks if t.doctor_id == p.id]
            done = [t for t in mine if t.state == "done"]
            ap = [a for a in appts if a.doctor_id == p.id]
            rated = [a for a in ap if a.rating]
            m = {"seen": len(done), "skipped": sum(1 for t in mine if t.state == "skipped"),
                 "booked": len(ap), "noShow": sum(1 for a in ap if a.status == "missed"),
                 "waitMin": _avg([(t.started_at - t.created) / 60 for t in done if t.started_at]),
                 "consultMin": _avg([(t.done_at - t.started_at) / 60 for t in done if t.done_at and t.started_at]),
                 "fees": sum(_fee(db, t, fees) for t in done),
                 "reviews": sum(1 for a in rated if (a.rating_note or "").strip()), "ratedHere": len(rated)}
        elif p.role in ("tech", "delivery"):
            mine = [o for o in orders if o.agent_id == p.id]
            done = [o for o in mine if o.done_at]
            m = {"jobs": len(mine), "done": len(done),
                 "toDoorMin": _avg([(o.arrived_at - o.started_at) / 60 for o in done if o.arrived_at and o.started_at]),
                 "ratedHere": sum(1 for o in mine if o.visit_rating)}
        elif kind_of.get(p.store_id) == "pharmacy":
            mine = [b for b in bills if b.by == p.id]
            m = {"bills": len(mine), "sales": sum(int(b.total or 0) for b in mine)}
        elif kind_of.get(p.store_id) == "hospital" and p.role in ("staff", "nurse", "manager"):
            m = {"vitals": sum(1 for t in toks if (t.vitals or {}).get("by") == p.id)}
        if kind_of.get(p.store_id) == "lab" and p.role not in ("tech", "delivery"):
            reg = [v for v in visits if v.by == p.id]
            signed = [v for v in visits if v.signed_by == p.id]
            if reg or signed or p.role == "pathologist":
                m.update({"registered": len(reg), "signed": len(signed),
                          "tatHours": _avg([(v.signed_at - v.t) / 3600 for v in signed if v.signed_at])})
        out.append({"id": p.id, "name": (p.name or "").strip() or ROLE.get(p.role, p.role), "role": ROLE.get(p.role, p.role),
                    "unit": names.get(p.store_id, ""), "active": bool(p.active), "lastIn": p.last_login,
                    "rating": round(p.rating, 1) if (p.rating_n or 0) else None, "ratingN": p.rating_n or 0,
                    "specialty": p.specialty or "", "verified": bool(p.verified) if p.role == "doctor" else None, "metrics": m})
    order = {"Doctor": 0, "Technician": 1, "Pathologist": 2, "Pharmacist": 3, "Desk": 4, "Nurse": 5, "Manager": 6, "Owner": 7}
    out.sort(key=lambda x: (order.get(x["role"], 9), x["name"].lower()))
    return {"days": days, "units": [{"id": x.id, "name": x.name, "kind": x.kind} for x in stores], "people": out,
            "note": "From the portal's own records. Ratings are families' stars after a completed visit."}


# ---- cashless cover the hospital accepts ------------------------------------------------------------------------------
class CoverIn(BaseModel):
    insurers: list[str] = Field(default_factory=list, max_length=60)
    schemes: list[str] = Field(default_factory=list, max_length=20)
    cashless: bool = True


@r.get("/cover")
def get_cover(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    from .schemes import SCHEMES
    s = my_store(db, u)
    c = (s.profile or {}).get("cover") or {}
    return {"insurers": c.get("insurers") or [], "schemes": c.get("schemes") or [], "cashless": bool(c.get("cashless")),
            "schemeChoices": [{"id": k, "name": v["name"]} for k, v in SCHEMES.items()], "insurerChoices": INSURERS}


@r.put("/cover")
def put_cover(b: CoverIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    from .schemes import SCHEMES
    if u.role not in ("owner", "manager"):
        raise HTTPException(403, "Only the owner or a manager can change this.")
    s = my_store(db, u)
    if s.kind != "hospital":
        raise HTTPException(400, "Cashless cover is set by the hospital.")
    seen: dict[str, str] = {}
    for x in b.insurers:
        v = " ".join((x or "").split())[:60]
        canon = next((k for k in INSURERS if k.lower() == v.lower()), v)   # "star health" → "Star Health"
        if v and _norm(canon) not in seen:
            seen[_norm(canon)] = canon
    ins = sorted(seen.values(), key=str.lower)
    sch = [k for k in dict.fromkeys(b.schemes) if k in SCHEMES]
    s.profile = {**(s.profile or {}), "cover": {"insurers": ins, "schemes": sch, "cashless": bool(b.cashless), "t": now(), "by": u.id}}
    flag_modified(s, "profile")
    db.add(Audit(who=u.email, what=f"cover.set {s.id}", detail=f"{len(ins)} insurers, {len(sch)} schemes"))
    return {"ok": True, "insurers": ins, "schemes": sch, "cashless": bool(b.cashless)}


# Insurers and TPAs families most often carry in India (names as printed on cards). The hospital ticks what it takes.
INSURERS = ["Star Health", "Niva Bupa", "HDFC ERGO", "ICICI Lombard", "Care Health", "Aditya Birla Health", "Bajaj Allianz",
            "Tata AIG", "SBI General", "ManipalCigna", "New India Assurance", "United India", "National Insurance", "Oriental Insurance",
            "Reliance General", "Future Generali", "IFFCO Tokio", "Galaxy Health", "Narayana Health Insurance",
            "Medi Assist (TPA)", "MDIndia (TPA)", "Paramount (TPA)", "Vidal Health (TPA)", "Health India (TPA)", "Raksha (TPA)", "FHPL (TPA)"]


def _norm(x: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]", "", (x or "").lower().replace("insurance", "").replace("health", "").replace("general", "").replace("(tpa)", ""))


def accepts(s: Store, scheme: str, insurer: str, tpa: str = "") -> bool:
    """Does this hospital take this card cashless? Government schemes by id; private cover by insurer or TPA name."""
    c = (s.profile or {}).get("cover") or {}
    if not c.get("cashless", True):
        return False
    if scheme in (c.get("schemes") or []):
        return True
    names = {_norm(x) for x in (c.get("insurers") or [])}
    names.discard("")
    want = [w for w in (_norm(insurer), _norm(tpa)) if w]
    return any(w in names or any(w in n or n in w for n in names if len(n) >= 4) for w in want)
