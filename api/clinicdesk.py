"""The clinic desk (r178): follow-ups that actually come back, vitals and payment on each OP token, video visits
and the papers a cashless claim needs.

A follow-up is "booked" only when the patient is really in a queue or has an appointment here after it was asked
for; that is worked out, never ticked by hand. Reminders go on WhatsApp when the business number is set up, and
to the app for families who use it; otherwise the desk gets a link to send from its own phone. We do not claim a
message was seen: WhatsApp's read receipts are not something this server receives.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .fieldcrypt import blind, phone_key
from .db import get_db
from .models import Appointment, ClaimFile, ClinicFollow, PartnerUser, Store, Token, User, now
from .partner import me

r = APIRouter(prefix="/api/partner/clinic")
DOCS = ["Policy card and ID", "Doctor’s note and estimate", "Reports for this visit"]


def _clinic(db: Session, u: PartnerUser) -> Store:
    s = db.get(Store, u.store_id)
    if not s or s.kind != "hospital":
        raise HTTPException(404, "This is for hospitals and clinics.")
    return s


def _e164(p: str) -> str:
    d = "".join(c for c in (p or "") if c.isdigit())
    return ("+91" + d[-10:]) if len(d) >= 10 else ""


def follow_from_visit(db: Session, t: Token, doctor: PartnerUser, nxt: str, rx: dict) -> None:
    try:
        date.fromisoformat(nxt[:10])
    except ValueError:
        return
    reason = rx.get("diagnosis") or t.why or "Follow-up"
    if rx.get("tests"):
        reason = (reason + " · " + ", ".join(x["name"] for x in rx["tests"][:2]) + " before")[:160]
    old = db.scalar(select(ClinicFollow).where(ClinicFollow.token_id == t.id))
    f = old or ClinicFollow(store_id=t.store_id, token_id=t.id)
    f.doctor_id, f.name, f.phone, f.household_id, f.member_id = doctor.id, t.member or "Patient", t.phone or "", t.household_id or "", t.member_id or ""
    f.reason, f.due = reason[:160], nxt[:10]
    if not old:
        db.add(f)


def _booked(db: Session, f: ClinicFollow) -> bool:
    if f.household_id:
        if db.scalar(select(Token.id).where(Token.store_id == f.store_id, Token.household_id == f.household_id,
                                            Token.created >= f.t, Token.id != f.token_id).limit(1)):
            return True
        if db.scalar(select(Appointment.id).where(Appointment.store_id == f.store_id, Appointment.household_id == f.household_id,
                                                  Appointment.created >= f.t, Appointment.status.in_(("requested", "confirmed", "rescheduled", "done"))).limit(1)):
            return True
    if f.phone:
        d = "".join(c for c in f.phone if c.isdigit())[-10:]
        if d and db.scalar(select(Token.id).where(Token.store_id == f.store_id, Token.phone_ix == blind(d),
                                                  Token.created >= f.t, Token.id != f.token_id).limit(1)):
            return True
    return False


def follow_json(db: Session, f: ClinicFollow, docs: dict) -> dict:
    booked = _booked(db, f)
    due = date.fromisoformat(f.due)
    return {"id": f.id, "name": f.name, "phone": ("•••••" + "".join(c for c in f.phone if c.isdigit())[-5:]) if f.phone else "",
            "hasPhone": bool(_e164(f.phone)), "app": bool(f.household_id), "doctor": docs.get(f.doctor_id, ""), "doctorId": f.doctor_id,
            "reason": f.reason, "due": f.due, "dueDay": due.strftime("%a %-d %b"), "days": (due - date.today()).days,
            "reminded": f.reminded_at, "remindedBy": f.reminded_by, "booked": booked, "closed": f.closed}


def _docs(db: Session, sid: str) -> dict:
    return {d.id: d.name for d in db.scalars(select(PartnerUser).where(PartnerUser.store_id == sid, PartnerUser.role == "doctor")).all()}


@r.get("/today")
def today(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _clinic(db, u)
    d0 = date.today()
    docs = _docs(db, s.id)
    q = select(ClinicFollow).where(ClinicFollow.store_id == s.id, ClinicFollow.closed == "",
                                   ClinicFollow.due >= (d0 - timedelta(days=7)).isoformat(), ClinicFollow.due <= (d0 + timedelta(days=7)).isoformat())
    if u.role == "doctor":
        q = q.where(ClinicFollow.doctor_id == u.id)
    rows = [follow_json(db, f, docs) for f in db.scalars(q.order_by(ClinicFollow.due)).all()]
    week = [x for x in rows if 0 <= x["days"] <= 7]
    missed = [x for x in rows if x["days"] < 0]
    vids = db.scalars(select(Appointment).where(Appointment.store_id == s.id, Appointment.kind == "video",
                                                Appointment.slot_date == d0.isoformat(), Appointment.status == "confirmed")
                      .order_by(Appointment.slot_time)).all()
    hm = datetime.now().strftime("%H:%M")
    nxt = next((a for a in vids if (a.slot_time or "99") >= hm), None)
    claims = db.scalars(select(ClaimFile).where(ClaimFile.store_id == s.id, ClaimFile.status == "papers").order_by(ClaimFile.t.desc()).limit(6)).all()
    return {"kpi": {"due": len(week), "reminded": sum(1 for x in week if x["reminded"]), "booked": sum(1 for x in week if x["booked"]),
                    "missed": len(missed), "rebooked": sum(1 for x in missed if x["booked"]), "video": len(vids), "nextVideo": nxt.slot_time if nxt else ""},
            "open": [x for x in rows if not x["booked"]],
            "video": {"id": nxt.id, "name": nxt.member_name, "why": nxt.why, "time": nxt.slot_time, "doctor": nxt.doctor} if nxt else None,
            "claims": [claim_json(c) for c in claims], "whatsapp": _wa_ready()}


def _wa_ready() -> bool:
    from . import whatsapp
    return whatsapp.ready()


class FollowIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    phone: str = ""
    doctorId: str = ""
    reason: str = ""
    due: str


@r.post("/follows")
def add_follow(body: FollowIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _clinic(db, u)
    try:
        date.fromisoformat(body.due)
    except ValueError:
        raise HTTPException(400, "Due date: YYYY-MM-DD")
    hh = ""
    d = "".join(c for c in body.phone if c.isdigit())[-10:]
    if len(d) == 10:
        hit = db.scalar(select(User).where(User.phone_ix == phone_key(d)))
        hh = hit.household_id if hit and hit.household_id else ""
    f = ClinicFollow(store_id=s.id, doctor_id=body.doctorId or (u.id if u.role == "doctor" else ""), name=body.name.strip(),
                     phone=body.phone.strip()[:20], household_id=hh, reason=body.reason.strip()[:160], due=body.due)
    db.add(f)
    db.flush()
    return {"follow": follow_json(db, f, _docs(db, s.id))}


def _follow(db: Session, s: Store, fid: str) -> ClinicFollow:
    f = db.get(ClinicFollow, fid)
    if not f or f.store_id != s.id:
        raise HTTPException(404)
    return f


def _remind(db: Session, s: Store, f: ClinicFollow, docs: dict) -> dict:
    from . import whatsapp
    from .inbox import notify
    doc = docs.get(f.doctor_id, "")
    due = date.fromisoformat(f.due).strftime("%A %-d %B")
    text = (f"{s.name}: {f.name}, Dr {doc} would like to see you again by {due}" if doc else f"{s.name}: {f.name}, your follow-up visit is due by {due}")
    text += (f" ({f.reason})" if f.reason else "") + (f". Reply or call {s.phone} to book." if s.phone else ".")
    how, link = "", ""
    if f.household_id:
        notify(db, f.household_id, "appointment", f"Follow-up due · {s.name}", text, {"store": s.id, "follow": f.id}, f.member_id or "", "/app")
        how = "app"
    p = _e164(f.phone)
    if p and whatsapp.send(p, text):
        how = "whatsapp"
    elif p and not how:
        link = f"https://wa.me/{p.lstrip('+')}?text={quote(text)}"
        how = "desk"
    if how:
        f.reminded_at, f.reminded_by = now(), how
    return {"how": how, "link": link}


@r.post("/follows/{fid}/remind")
def remind(fid: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _clinic(db, u)
    f = _follow(db, s, fid)
    docs = _docs(db, s.id)
    out = _remind(db, s, f, docs)
    if not out["how"]:
        raise HTTPException(400, "No phone number or app for this patient. Add a phone number.")
    return out | {"follow": follow_json(db, f, docs)}


@r.post("/follows/remind-due")
def remind_due(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Everyone due in the next three days who hasn't been reminded and hasn't booked. Desk links come back for
    the ones the server could not send itself."""
    s = _clinic(db, u)
    d0 = date.today()
    docs = _docs(db, s.id)
    rows = db.scalars(select(ClinicFollow).where(ClinicFollow.store_id == s.id, ClinicFollow.closed == "", ClinicFollow.reminded_at.is_(None),
                                                 ClinicFollow.due >= d0.isoformat(), ClinicFollow.due <= (d0 + timedelta(days=3)).isoformat())).all()
    sent, links = 0, []
    for f in rows:
        if _booked(db, f):
            continue
        o = _remind(db, s, f, docs)
        if o["how"] in ("app", "whatsapp"):
            sent += 1
        if o["link"]:
            links.append({"name": f.name, "link": o["link"]})
    return {"sent": sent, "links": links}


class CloseIn(BaseModel):
    how: str = "done"


@r.post("/follows/{fid}/close")
def close(fid: str, body: CloseIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _clinic(db, u)
    f = _follow(db, s, fid)
    f.closed = body.how if body.how in ("done", "cancelled") else "done"
    from .activity import act
    act(db, u, "clinic", f"Follow-up for {f.name or 'patient'} closed · {f.closed}", f.id)
    return {"ok": True}


@r.post("/follows/{fid}/queue")
def to_queue(fid: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """The patient is here (or on the phone, coming now): put them in today's queue for their doctor."""
    from sqlalchemy import func

    from .queue import today as qday
    s = _clinic(db, u)
    f = _follow(db, s, fid)
    if not f.doctor_id:
        raise HTTPException(400, "Choose the doctor first.")
    day = qday()
    last = db.scalar(select(func.max(Token.number)).where(Token.store_id == s.id, Token.doctor_id == f.doctor_id, Token.day == day)) or 0
    t = Token(store_id=s.id, doctor_id=f.doctor_id, household_id=f.household_id, member_id=f.member_id, member=f.name,
              phone=f.phone, why=("Follow-up · " + f.reason)[:160], day=day, number=last + 1, kind="walkin", state="waiting", created=now())
    db.add(t)
    db.flush()
    return {"token": t.number}


# ---- the OP token: vitals at the desk, how the visit was paid
class VitalsIn(BaseModel):
    bp: str = ""
    pulse: int | None = Field(None, ge=20, le=250)
    temp: float | None = Field(None, ge=90, le=110)
    weight: float | None = Field(None, ge=1, le=300)
    spo2: int | None = Field(None, ge=50, le=100)


def _tok(db: Session, s: Store, tid: str) -> Token:
    t = db.get(Token, tid)
    if not t or t.store_id != s.id:
        raise HTTPException(404)
    return t


@r.post("/tokens/{tid}/vitals")
def vitals(tid: str, body: VitalsIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _clinic(db, u)
    t = _tok(db, s, tid)
    bp = body.bp.replace(" ", "")
    if bp:
        a, _, b = bp.partition("/")
        if not (a.isdigit() and b.isdigit() and 50 <= int(a) <= 260 and 30 <= int(b) <= 160):
            raise HTTPException(400, "BP like 120/80")
    t.vitals = {k: v for k, v in {"bp": bp, "pulse": body.pulse, "temp": body.temp, "weight": body.weight, "spo2": body.spo2}.items() if v not in (None, "")} | {"t": now(), "by": u.name or u.email}
    return {"vitals": t.vitals}


class PaidIn(BaseModel):
    how: str


@r.post("/tokens/{tid}/paid")
def paid(tid: str, body: PaidIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _clinic(db, u)
    t = _tok(db, s, tid)
    if body.how not in ("cash", "upi", "card", "online", "uhqr", ""):
        raise HTTPException(400, "cash, upi, card, online or uhqr")
    if body.how == "uhqr" and not _qr_on():
        raise HTTPException(409, "The Urban Health QR isn't switched on yet. Take cash, UPI or card.")
    t.paid = body.how
    from .activity import act
    act(db, u, "clinic", f"Token {t.number} · {t.member or 'patient'} · paid {t.paid}", t.id)
    return {"paid": t.paid}


# ---- the Urban Health QR at the desk ----------------------------------------------------------------------------------
# A walk-in can pay the fee to Urban Health instead of the hospital's own UPI: the desk shows our QR with the exact
# fee and the token in the note, the patient pays in any UPI app, and the desk marks it "uhqr". That money is ours to
# settle to the hospital with online fees (less commission); the admin matches it on the bank statement.
def _qr_on() -> bool:
    from .upipay import enabled
    return enabled()


def _fee(db: Session, t: Token) -> int:
    d = db.get(PartnerUser, t.doctor_id) if t.doctor_id else None
    return int((d.fee if d else 0) or 0)


@r.get("/payqr")
def payqr(token: str = "", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _clinic(db, u)
    fee = _fee(db, _tok(db, s, token)) if token else 0
    return {"on": _qr_on(), "fee": fee}


@r.get("/tokens/{tid}/qr.svg")
def token_qr(tid: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    import io

    import qrcode
    import qrcode.image.svg
    from fastapi.responses import Response

    from .upipay import accounts, upi_link
    s = _clinic(db, u)
    t = _tok(db, s, tid)
    fee = _fee(db, t)
    if not _qr_on() or fee <= 0:
        raise HTTPException(404, "No fee to collect, or the Urban Health QR is off.")
    note = f"UH OP {t.day.replace('-', '')} {s.id[-4:].upper()} T{t.number}"
    img = qrcode.make(upi_link(accounts()[0], fee, note), image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "private, no-store"})


# ---- cashless claims: which papers are in
def claim_json(c: ClaimFile) -> dict:
    have = sum(1 for d in c.docs or [] if d.get("have"))
    return {"id": c.id, "name": c.name, "insurer": c.insurer, "what": c.what, "docs": c.docs, "have": have, "need": len(c.docs or []),
            "status": c.status, "app": bool(c.household_id), "hasPhone": bool(_e164(c.phone))}


class ClaimIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    phone: str = ""
    insurer: str = ""
    what: str = ""
    docs: list[str] = []


@r.get("/claims")
def claims(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _clinic(db, u)
    return {"claims": [claim_json(c) for c in db.scalars(select(ClaimFile).where(ClaimFile.store_id == s.id).order_by(ClaimFile.t.desc()).limit(50)).all()]}


@r.post("/claims")
def add_claim(body: ClaimIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _clinic(db, u)
    d = "".join(c for c in body.phone if c.isdigit())[-10:]
    hh = ""
    if len(d) == 10:
        hit = db.scalar(select(User).where(User.phone_ix == phone_key(d)))
        hh = hit.household_id if hit and hit.household_id else ""
    labels = [x.strip()[:60] for x in (body.docs or DOCS) if x.strip()][:12]
    c = ClaimFile(store_id=s.id, name=body.name.strip(), phone=body.phone.strip()[:20], household_id=hh, insurer=body.insurer.strip()[:80],
                  what=body.what.strip()[:160], docs=[{"label": x, "have": False} for x in labels])
    db.add(c)
    db.flush()
    return {"claim": claim_json(c)}


class DocIn(BaseModel):
    label: str
    have: bool


@r.post("/claims/{cid}/doc")
def claim_doc(cid: str, body: DocIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _clinic(db, u)
    c = db.get(ClaimFile, cid)
    if not c or c.store_id != s.id:
        raise HTTPException(404)
    docs = [dict(d) for d in c.docs or []]
    hit = next((d for d in docs if d["label"] == body.label), None)
    if hit:
        hit["have"] = body.have
    else:
        docs.append({"label": body.label.strip()[:60], "have": body.have})
    c.docs = docs
    return {"claim": claim_json(c)}


class AskIn(BaseModel):
    label: str


@r.post("/claims/{cid}/ask")
def claim_ask(cid: str, body: AskIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    from . import whatsapp
    from .inbox import notify
    s = _clinic(db, u)
    c = db.get(ClaimFile, cid)
    if not c or c.store_id != s.id:
        raise HTTPException(404)
    text = f"{s.name}: {c.name}, for your cashless claim with {c.insurer or 'your insurer'} we still need your {body.label.lower()}. Please bring it or send a photo."
    how, link = "", ""
    if c.household_id:
        notify(db, c.household_id, "message", f"{s.name} needs a paper for your claim", text, {"store": s.id, "claim": c.id}, "", "/app")
        how = "app"
    p = _e164(c.phone)
    if p and whatsapp.send(p, text):
        how = "whatsapp"
    elif p and not how:
        how, link = "desk", f"https://wa.me/{p.lstrip('+')}?text={quote(text)}"
    if not how:
        raise HTTPException(400, "No phone number or app for this patient.")
    return {"how": how, "link": link}


class ClaimStatus(BaseModel):
    status: str


@r.post("/claims/{cid}/status")
def claim_status(cid: str, body: ClaimStatus, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _clinic(db, u)
    c = db.get(ClaimFile, cid)
    if not c or c.store_id != s.id:
        raise HTTPException(404)
    if body.status not in ("papers", "sent", "approved", "denied"):
        raise HTTPException(400)
    c.status = body.status
    from .activity import act
    act(db, u, "clinic", f"Claim for {c.name or 'patient'} · {c.status}", c.id)
    return {"claim": claim_json(c)}

