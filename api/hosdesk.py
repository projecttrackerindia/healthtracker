"""Hospital desk (Urban Health, 11 Dec 2026): the shared front-desk screen, signed in with a staff PIN.

A front desk is one PC that four people share across a morning. Typing an email and a 15-character password
every time somebody steps away is why desks stay signed in as whoever came first. So the PC itself is approved
once by the hospital's owner (a signed device token kept on that PC), and on an approved PC a person picks their
own tile and types a 6-digit PIN. The PIN works only on approved PCs, five wrong tries lock it for 15 minutes,
and every sign-in is logged against the person and the PC.

The rest of the desk is the queue that already runs (api/queue.py) seen across every doctor at once, plus
check-in for the day's appointments, doctors' timings and the morning summary.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import get_db
from .models import Appointment, DeskDevice, PartnerUser, QueueLate, Store, Token, now
from .partner import COOKIE, me
from .queue import IST, OPEN_STATES, late_of, pace, today, token_json
from .security import check_pw, hash_pw, sign, verify

r = APIRouter(prefix="/api/partner/hos")

DESK_ROLES = ("owner", "manager", "staff", "doctor", "nurse")
PIN_TRIES = 5
PIN_LOCK = 15 * 60
SHIFT_HOURS = 12
DEVICE_DAYS = 180
WEAK = {"000000", "111111", "123456", "654321", "121212", "112233", "123123", "999999", "222222", "555555", "666666",
        "777777", "888888", "333333", "444444", "101010", "012345", "098765"}
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


# ------------------------------------------------------------------------------------------------ helpers
def _hospital(db: Session, u: PartnerUser) -> Store:
    s = db.get(Store, u.store_id)
    if not s or not s.active or s.kind != "hospital":
        raise HTTPException(404, "The desk is for hospitals and clinics.")
    if u.role not in DESK_ROLES:
        raise HTTPException(403, "This is the hospital desk.")
    return s


def desk_me(request: Request, db: Session = Depends(get_db, scope="function")) -> PartnerUser:
    u = me(request, db)
    _hospital(db, u)
    return u


def _initials(name: str) -> str:
    parts = [p for p in re.split(r"[\s.]+", (name or "").replace("Dr", "").strip()) if p]
    return ((parts[0][0] if parts else "?") + (parts[1][0] if len(parts) > 1 else "")).upper()


def _device(token: str | None, db: Session) -> dict:
    """The approved PC behind a request. The signed token alone is not enough: its row must exist and not be revoked."""
    p = verify(token) if token else None
    if not p or p.get("k") != "desk":
        raise HTTPException(401, "This PC is not approved for the desk. Ask the hospital owner to approve it.")
    row = db.get(DeskDevice, str(p.get("d") or ""))
    if not row or row.revoked or row.store_id != p.get("s"):
        raise HTTPException(401, "This PC's approval was removed. Ask the hospital owner to approve it again.")
    return p


def device_ok(db: Session, token: str | None, u: PartnerUser, dev: str | None) -> bool:
    """For partner.me(): a PIN session is good only with the approved PC it was started on."""
    try:
        p = _device(token, db)
    except HTTPException:
        return False
    return bool(dev) and p.get("d") == dev and p.get("s") == u.store_id


def _by_password(request: Request) -> None:
    """Some things need the person's password session, not a PIN typed at the counter."""
    p = verify(request.cookies.get(COOKIE)) or {}
    if p.get("pin"):
        raise HTTPException(403, "Sign in with your password to do this. A PIN is for the desk only.")


def _ist_hm() -> str:
    return datetime.now(IST).strftime("%H:%M")


def staff_json(p: PartnerUser) -> dict:
    return {"id": p.id, "name": p.name or p.email.split("@")[0], "role": p.role, "initials": _initials(p.name or p.email),
            "specialty": p.specialty or "", "hasPin": bool(p.pin_hash), "staffNo": p.staff_no or ""}


# ------------------------------------------------------------------------------------------------ approving a PC
class DeviceIn(BaseModel):
    name: str = Field("Front desk", max_length=40)


@r.post("/device")
def approve_device(body: DeviceIn, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    """The owner (signed in with their password) approves this PC. The token lives in the PC's browser storage."""
    if u.role not in ("owner", "manager"):
        raise HTTPException(403, "Only the owner or a manager approves a desk PC.")
    _by_password(request)
    s = db.get(Store, u.store_id)
    name = re.sub(r"[^\w .\-]", "", body.name or "Front desk").strip()[:40] or "Front desk"
    dev = secrets.token_hex(6)
    db.add(DeskDevice(id=dev, store_id=s.id, name=name, approved_by=u.id))
    tok = sign({"k": "desk", "s": s.id, "d": dev, "n": name, "by": u.id}, hours=DEVICE_DAYS * 24)
    from .activity import act
    act(db, u, "desk", f"Approved desk PC '{name}'", dev)
    db.commit()
    return {"device": tok, "name": name, "store": {"id": s.id, "name": s.name, "city": s.city or "", "area": s.area or ""}}


@r.get("/device")
def device_info(x_desk_device: str | None = Header(None), db: Session = Depends(get_db, scope="function")):
    """What the sign-in screen shows: the hospital, the PC's name and who can sign in here. No patient data."""
    p = _device(x_desk_device, db)
    s = db.get(Store, p["s"])
    if not s or not s.active:
        raise HTTPException(401, "This hospital is not active.")
    staff = db.scalars(select(PartnerUser).where(PartnerUser.store_id == s.id, PartnerUser.active == True,  # noqa: E712
                                                 PartnerUser.role.in_(DESK_ROLES)).order_by(PartnerUser.role, PartnerUser.name)).all()
    day = today()
    booked = db.scalar(select(func.count(Appointment.id)).where(Appointment.store_id == s.id, Appointment.status.in_(("confirmed", "rescheduled")),
                                                                 func.coalesce(func.nullif(Appointment.slot_date, ""), Appointment.date) == day)) or 0
    tokens = db.scalar(select(func.count(Token.id)).where(Token.store_id == s.id, Token.day == day)) or 0
    docs = [x for x in staff if x.role == "doctor"]
    return {"store": {"id": s.id, "name": s.name, "city": s.city or "", "area": s.area or ""}, "pc": p.get("n", "Front desk"),
            "staff": [staff_json(x) for x in staff if x.pin_hash][:24], "needsPin": sum(1 for x in staff if not x.pin_hash),
            "today": {"booked": booked, "tokens": tokens, "doctors": len(docs)}, "pq": True}


# ------------------------------------------------------------------------------------------------ PIN
class PinIn(BaseModel):
    staff: str = Field(..., max_length=32)
    pin: str = Field(..., min_length=6, max_length=6)


@r.post("/pin")
def pin_login(body: PinIn, request: Request, response: Response, x_desk_device: str | None = Header(None),
              db: Session = Depends(get_db, scope="function")):
    from .auth import limit
    limit(request, "desk-pin", 40, 600)
    p = _device(x_desk_device, db)
    u = db.get(PartnerUser, body.staff)
    if not u or not u.active or u.store_id != p["s"] or not u.pin_hash or u.role not in DESK_ROLES:
        raise HTTPException(401, "Pick your name, then type your PIN.")
    if (u.pin_locked or 0) > now():
        mins = max(1, round((u.pin_locked - now()) / 60))
        raise HTTPException(423, f"Too many wrong PINs. Try again in {mins} min, or sign in with your password.")
    if not re.fullmatch(r"\d{6}", body.pin) or not check_pw(body.pin, u.pin_hash):
        u.pin_fails = (u.pin_fails or 0) + 1
        left = PIN_TRIES - u.pin_fails
        if left <= 0:
            u.pin_fails, u.pin_locked = 0, now() + PIN_LOCK
            db.commit()
            raise HTTPException(423, "Too many wrong PINs. The PIN is locked for 15 minutes.")
        db.commit()
        raise HTTPException(401, f"That PIN is not right. {left} {'try' if left == 1 else 'tries'} left.")
    u.pin_fails, u.pin_locked, u.last_login = 0, 0, now()
    u.last_device = f"desk:{p.get('n', '')}"[:80]
    row = db.get(DeskDevice, p["d"])
    if row:  # checked by _device above; removed in the same instant, the next request is refused anyway
        row.last_seen, row.last_user = now(), u.id
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    # "pin" and "d" make this a desk session: partner.me() accepts it only on the desk's own APIs, and only
    # together with this PC's device token, so it ends the moment the PC is removed.
    response.set_cookie(COOKIE, sign({"id": u.id, "k": "partner", "e": int(u.session_epoch or 0), "pin": 1, "d": p["d"]}, hours=SHIFT_HOURS),
                        httponly=True, samesite="strict", secure=secure, max_age=SHIFT_HOURS * 3600, path="/")
    from .activity import act
    act(db, u, "desk", f"Signed in with PIN on {p.get('n', 'desk PC')}", p.get("d", ""))
    db.commit()
    return {"me": staff_json(u)}


class SetPinIn(BaseModel):
    pin: str = Field(..., min_length=6, max_length=6)
    password: str = Field("", max_length=200)


@r.put("/pin")
def set_pin(body: SetPinIn, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    """Set or change your own PIN. Needs your password, so a PC left signed in cannot be used to set someone's PIN."""
    if not re.fullmatch(r"\d{6}", body.pin):
        raise HTTPException(400, "A PIN is 6 digits.")
    if body.pin in WEAK or len(set(body.pin)) <= 2 or body.pin in "0123456789012" or body.pin in "9876543210987":
        raise HTTPException(400, "Choose a PIN that is harder to guess than a run or a repeat.")
    if not u.pw_hash or not check_pw(body.password or "", u.pw_hash):
        raise HTTPException(401, "Your password is needed to set a PIN.")
    u.pin_hash, u.pin_fails, u.pin_locked = hash_pw(body.pin), 0, 0
    db.commit()
    return {"ok": True}


@r.get("/staff")
def staff(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    """Everyone who can use the desk, with whether their PIN is set, for the owner's "Desk PINs" card."""
    if u.role not in ("owner", "manager"):
        raise HTTPException(403, "Only the owner or a manager sees the desk PINs.")
    rows = db.scalars(select(PartnerUser).where(PartnerUser.store_id == u.store_id, PartnerUser.active == True,  # noqa: E712
                                                PartnerUser.role.in_(DESK_ROLES)).order_by(PartnerUser.role, PartnerUser.name)).all()
    t = now()
    return {"staff": [{**staff_json(p), "locked": (p.pin_locked or 0) > t, "lastDesk": (p.last_device or "").startswith("desk:"),
                       "lastLogin": p.last_login or None} for p in rows]}


@r.post("/staff/{sid}/pin-reset")
def reset_pin(sid: str, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    """The owner clears a forgotten PIN. The person sets a new one after signing in with their password."""
    if u.role not in ("owner", "manager"):
        raise HTTPException(403, "Only the owner or a manager resets a PIN.")
    _by_password(request)
    p = db.get(PartnerUser, sid)
    if not p or p.store_id != u.store_id:
        raise HTTPException(404, "Not someone at this hospital.")
    p.pin_hash, p.pin_fails, p.pin_locked = "", 0, 0
    from .activity import act
    act(db, u, "desk", f"Cleared the PIN of {p.name or p.email}", p.id)
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------------------------------------ approved PCs
@r.get("/devices")
def devices(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    if u.role not in ("owner", "manager"):
        raise HTTPException(403, "Only the owner or a manager sees the approved PCs.")
    rows = db.scalars(select(DeskDevice).where(DeskDevice.store_id == u.store_id, DeskDevice.revoked == 0)
                      .order_by(DeskDevice.created)).all()
    names = {p.id: (p.name or p.email) for p in db.scalars(select(PartnerUser).where(PartnerUser.store_id == u.store_id)).all()}
    return {"devices": [{"id": d.id, "name": d.name, "approvedBy": names.get(d.approved_by, ""), "created": d.created,
                         "lastSeen": d.last_seen or None, "lastUser": names.get(d.last_user, "")} for d in rows]}


@r.delete("/devices/{did}")
def revoke_device(did: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    """Removing a PC takes effect at once: its token and every PIN session started on it stop working.
    A PIN session may do this too, since removing access is the safe direction."""
    if u.role not in ("owner", "manager"):
        raise HTTPException(403, "Only the owner or a manager removes a desk PC.")
    d = db.get(DeskDevice, did)
    if not d or d.store_id != u.store_id or d.revoked:
        raise HTTPException(404, "Not an approved PC at this hospital.")
    d.revoked, d.revoked_by = now(), u.id
    from .activity import act
    act(db, u, "desk", f"Removed desk PC '{d.name}'", d.id)
    db.commit()
    return {"ok": True}


@r.post("/lock")
def lock(response: Response):
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


# ------------------------------------------------------------------------------------------------ the desk, all doctors
def _appts_today(db: Session, store_id: str) -> list[Appointment]:
    """Today's visits, filtered by the database (this runs on every desk refresh; loading every booking the hospital
    ever had and filtering here slowed down with each day of history)."""
    day = today()
    return list(db.scalars(select(Appointment).where(Appointment.store_id == store_id, Appointment.kind == "visit",
                                                Appointment.status.in_(("confirmed", "rescheduled", "done")),
                                                (Appointment.slot_date == day) | (((Appointment.slot_date == "") | Appointment.slot_date.is_(None)) & (Appointment.date == day)))).all())


def _late_slot(t: str) -> bool:
    try:
        return bool(t) and t < _ist_hm()
    except Exception:
        return False


@r.get("/today")
def desk_today(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    s = db.get(Store, u.store_id)
    day = today()
    docs = db.scalars(select(PartnerUser).where(PartnerUser.store_id == s.id, PartnerUser.role == "doctor",
                                                PartnerUser.active == True).order_by(PartnerUser.name)).all()  # noqa: E712
    toks = db.scalars(select(Token).where(Token.store_id == s.id, Token.day == day).order_by(Token.number)).all()
    by_doc: dict[str, list[Token]] = {}
    for t in toks:
        by_doc.setdefault(t.doctor_id, []).append(t)
    dow = DAYS[datetime.now(IST).weekday()]
    doctors = []
    for d in docs:
        rows = by_doc.get(d.id, [])
        tm = d.timings or {}
        leave = day in (tm.get("leave") or [])
        cur = next((t for t in rows if t.state in ("called", "in")), None)
        late = late_of(db, s.id, d.id, day)
        doctors.append({"id": d.id, "name": d.name or d.email, "initials": _initials(d.name or ""), "specialty": d.specialty or "",
                        "room": (tm.get("room") or ""), "sessions": tm.get(dow) or [], "leave": leave, "late": late,
                        "paceMin": pace(db, s.id, d.id, day), "fee": int(d.fee or 0), "withNow": token_json(db, cur, counter=True) if cur else None,
                        "seen": sum(1 for t in rows if t.state == "done"), "total": len(rows),
                        "waiting": sum(1 for t in rows if t.state == "waiting"),
                        "tokens": [{"id": t.id, "n": t.number, "state": t.state, "member": t.member, "kind": t.kind,
                                    "vitals": bool(t.vitals), "paid": t.paid or "", "waitedMin": max(0, round((now() - t.created) / 60)), "priority": t.priority or "",
                                    "prioritySrc": t.priority_src or ""}
                                   for t in rows]})
    appts = _appts_today(db, s.id)
    arrived = {t.appt_id for t in toks if t.appt_id}
    due = [a for a in appts if a.id not in arrived and a.status not in ("done", "cancelled", "declined", "held")]
    waiting = [t for t in toks if t.state == "waiting"]
    waits = [max(0, round(((t.called_at or now()) - t.created) / 60)) for t in toks if t.state != "skipped"]
    fee = {d.id: int(d.fee or 0) for d in docs}
    collected = sum(fee.get(t.doctor_id, 0) for t in toks if t.paid)
    owed = sum(fee.get(t.doctor_id, 0) for t in toks if not t.paid and t.state != "skipped")
    needs = []
    for a in due:
        if _late_slot(a.slot_time or a.time):
            needs.append({"kind": "late", "title": f"{a.member_name or 'Patient'} · {a.slot_time or a.time} slot passed",
                          "sub": f"Not checked in · {a.doctor or 'any doctor'}", "appt": a.id})
    for t in waiting:
        if not t.paid and (now() - t.created) > 20 * 60:
            needs.append({"kind": "pay", "title": f"{t.member} · token {t.number} has not paid", "sub": "Waiting for over 20 minutes", "token": t.id})
    for a in db.scalars(select(Appointment).where(Appointment.store_id == s.id, Appointment.pay == "refund_pending")
                        .order_by(Appointment.updated).limit(5)).all():
        needs.append({"kind": "refund", "title": f"₹{a.refund or 0:,} refund to {a.member_name or 'a patient'} not sent yet",
                      "sub": "Razorpay could not take it. It is retried every minute; nothing to do unless this stays.", "appt": a.id})
    for d in doctors:
        if d["late"]:
            needs.append({"kind": "doctor", "title": f"{d['name']} running {d['late']['min']} min late",
                          "sub": f"{d['waiting']} waiting were told the new time", "doctor": d["id"]})
    return {"day": day, "now": _ist_hm(), "store": {"id": s.id, "name": s.name, "city": s.city or "", "area": s.area or ""},
            "me": staff_json(u),
            "kpi": {"waiting": len(waiting), "seen": sum(1 for t in toks if t.state == "done"), "tokens": len(toks),
                    "booked": len(appts), "arrived": len(arrived), "notArrived": len(due),
                    "walkins": sum(1 for t in toks if t.kind == "walkin"), "noShows": sum(1 for t in toks if t.state == "skipped"),
                    "avgWait": round(sum(waits) / len(waits)) if waits else None,
                    "unpaid": sum(1 for t in toks if not t.paid and t.state != "skipped"),
                    "paid": {k: sum(1 for t in toks if t.paid == k) for k in ("upi", "card", "cash", "online", "uhqr")},
                    "collected": collected, "due": owed,
                    "roomsBusy": sum(1 for d in doctors if d["withNow"]), "rooms": sum(1 for d in doctors if not d["leave"])},
            "doctors": doctors, "needs": needs[:8],
            "arrivals": [{"id": a.id, "name": a.member_name or "Patient", "time": a.slot_time or a.time, "doctor": a.doctor,
                          "why": a.why, "late": _late_slot(a.slot_time or a.time), "paid": (a.pay or "") == "paid", "fee": a.fee or 0,
                          "priority": a.priority or "", "code": a.pass_code or ""} for a in sorted(due, key=lambda a: a.slot_time or a.time)][:30]}


class CheckIn(BaseModel):
    doctor: str = Field("", max_length=32)
    priority: str = Field("", max_length=12)


@r.post("/appointments/{aid}/checkin")
def checkin(aid: str, body: CheckIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    """The patient with a booking is here: they join the doctor's queue as an appointment token, once."""
    a = db.get(Appointment, aid)
    if not a or a.store_id != u.store_id:
        raise HTTPException(404, "Booking not found")
    from .opbook import check_in
    t = check_in(db, a, body.priority, body.doctor, by_desk=True)
    db.commit()
    return token_json(db, t, counter=True)


class PriorityIn(BaseModel):
    priority: str = Field("", max_length=12)


@r.post("/tokens/{tid}/priority")
def set_priority(tid: str, body: PriorityIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    """The desk checks a priority the patient declared (keep it, change it or clear it), or gives one. From then on
    it counts as the desk's. Every change is in the activity log."""
    from .opbook import PRIORITY, PRIORITY_LABEL
    from .queue import token_json
    t = db.get(Token, tid)
    if not t or t.store_id != u.store_id or t.day != today():
        raise HTTPException(404, "Token not found")
    if t.state not in OPEN_STATES:
        raise HTTPException(409, "This token is already closed.")
    p = body.priority if body.priority in PRIORITY else ""
    before = t.priority or ""
    t.priority, t.priority_src = p, "desk" if p else ""
    from .activity import act
    what = (f"Checked {PRIORITY_LABEL[p]}" if p == before else f"Priority {PRIORITY_LABEL.get(before, 'none')} → {PRIORITY_LABEL.get(p, 'none')}") if (p or before) else "No priority"
    act(db, u, "desk", f"Token {t.number} · {t.member} · {what}", t.id)
    db.commit()
    return token_json(db, t, counter=True)


# ------------------------------------------------------------------------------------------------ doctors' timings
class TimingsIn(BaseModel):
    room: str = Field("", max_length=12)
    week: dict[str, list[list[str]]] = {}
    leave: list[str] = []


def _hm(x: str) -> bool:
    return bool(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", x or ""))


@r.get("/timings")
def timings(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    docs = db.scalars(select(PartnerUser).where(PartnerUser.store_id == u.store_id, PartnerUser.role == "doctor",
                                                PartnerUser.active == True).order_by(PartnerUser.name)).all()  # noqa: E712
    return {"doctors": [{"id": d.id, "name": d.name or d.email, "initials": _initials(d.name or ""), "specialty": d.specialty or "",
                         "room": (d.timings or {}).get("room", ""), "week": {k: (d.timings or {}).get(k, []) for k in DAYS},
                         "leave": (d.timings or {}).get("leave", [])} for d in docs], "days": list(DAYS),
            "canChange": u.role in ("owner", "manager")}


@r.put("/timings/{did}")
def set_timings(did: str, body: TimingsIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    if u.role not in ("owner", "manager") and u.id != did:
        raise HTTPException(403, "Only the owner, a manager or the doctor changes these timings.")
    d = db.get(PartnerUser, did)
    if not d or d.store_id != u.store_id or d.role != "doctor":
        raise HTTPException(404, "Not a doctor at this hospital.")
    week = {}
    for k in DAYS:
        spans = []
        for sp in (body.week.get(k) or [])[:4]:
            if len(sp) != 2 or not (_hm(sp[0]) and _hm(sp[1])) or sp[0] >= sp[1]:
                raise HTTPException(400, f"{k.title()}: a session is a start and an end, like 09:00 to 13:00.")
            spans.append([sp[0], sp[1]])
        spans.sort()
        for a, b in zip(spans, spans[1:]):
            if b[0] < a[1]:
                raise HTTPException(400, f"{k.title()}: two sessions overlap.")
        week[k] = spans
    leave = sorted({x for x in body.leave if re.fullmatch(r"\d{4}-\d{2}-\d{2}", x)})[-60:]
    d.timings = {**week, "room": re.sub(r"[^\w\- ]", "", body.room)[:12], "leave": leave}
    db.commit()
    return timings(db, u)


# ------------------------------------------------------------------------------------------------ security status
@r.get("/security")
def security(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    from . import pqc
    st = pqc.selftest()
    return {"crypto": pqc.public_info(), "selftest": st,
            "pins": {"set": db.scalar(select(func.count(PartnerUser.id)).where(PartnerUser.store_id == u.store_id, PartnerUser.pin_hash != "")) or 0,
                     "tries": PIN_TRIES, "lockMin": PIN_LOCK // 60, "shiftHours": SHIFT_HOURS}}
