"""OP slot booking: a family picks a real slot from the doctor's own timings and is booked at once.

Before this, a family could only *ask* for a time and wait for the desk to confirm it. Now:

  * Slots come from each doctor's timings on the desk (sessions, slot length, leave days), never a fixed grid.
  * A share of every session stays free for walk-ins (30% unless the hospital says otherwise), spread across the
    session so the walk-in line never waits for a block at the end.
  * A slot is booked once (or `perSlot` times). The check and the booking happen under a lock on the doctor's row,
    so two phones tapping the same slot in the same second cannot both get it.
  * A visit booked in the app is paid through Urban Health (Razorpay) whenever online payment is live; the desk
    takes cash, UPI, card or the Urban Health QR only for walk-ins. A paid slot is held for 10 minutes while
    Checkout is open and released if the payment never lands.
  * Cancel or move for free until 2 hours before; after that half the fee comes back; nothing after the slot has
    passed. When the hospital cancels (a doctor on leave, say) the family always gets the whole fee back.
  * Every booking has a pass: a QR and a six-letter code the kiosk or the desk scans to check the patient in. The
    token carries the patient's priority (senior, pregnant, disability, or an emergency set by the desk), and
    priority tokens are called first.
  * Not checked in 30 minutes after the slot: the booking is marked missed and the family is offered the next slot.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import os
import secrets
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import get_db
from .models import Appointment, PartnerUser, Store, Token, now

IST = ZoneInfo("Asia/Kolkata")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
OP_DEFAULTS = {"slotMin": 10, "perSlot": 1, "walkinPct": 30, "pay": "optional", "freeCancelH": 2, "lateRefundPct": 50,
               "noShowMin": 30, "aheadDays": 7, "instant": True}
OCCUPY = ("confirmed", "rescheduled", "held")
PRIORITY = {"emergency": 0, "senior": 1, "pregnant": 1, "disability": 1}
PRIORITY_LABEL = {"emergency": "Emergency", "senior": "Senior citizen", "pregnant": "Pregnant", "disability": "Person with disability"}
CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"         # no 0/O, 1/I/L: read aloud at a busy desk
HOLD_S = 600
RELEASED = "Payment didn't finish, so the slot was released."


def rank(p: str) -> int:
    return PRIORITY.get(p or "", 2)


def op_cfg(s: Store | None) -> dict:
    c = dict(OP_DEFAULTS)
    c.update(((s.profile or {}).get("op") or {}) if s else {})
    return c


def _ist(t: int | None = None) -> datetime:
    return datetime.fromtimestamp(t or now(), IST)


def _epoch(date: str, hm: str) -> int:
    y, m, d = map(int, date.split("-"))
    h, mi = map(int, hm.split(":"))
    return int(datetime(y, m, d, h, mi, tzinfo=IST).timestamp())


def _m(hm: str) -> int:
    h, m = hm.split(":")
    return int(h) * 60 + int(m)


def _hm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def on_leave(d: PartnerUser, date: str) -> bool:
    return date in ((d.timings or {}).get("leave") or [])


def sessions(d: PartnerUser, date: str) -> list[tuple[str, str]]:
    if on_leave(d, date):
        return []
    wd = DAYS[datetime.strptime(date, "%Y-%m-%d").weekday()]
    out = []
    for x in (d.timings or {}).get(wd) or []:
        try:
            if len(x) == 2 and _m(x[0]) < _m(x[1]):
                out.append((x[0], x[1]))
        except Exception:
            continue
    return out


def grid(s: Store, d: PartnerUser, date: str) -> list[dict]:
    """Every slot in the doctor's sessions that day, with the walk-in ones marked. Walk-in slots are spread out:
    with 30% kept for walk-ins, roughly every third slot is theirs."""
    c = op_cfg(s)
    step = max(5, min(60, int(c["slotMin"])))
    share = max(0, min(90, int(c["walkinPct"])))
    every = round(100 / share) if share else 0
    out = []
    for a, b in sessions(d, date):
        i = 0
        for m in range(_m(a), _m(b) - step + 1, step):
            walk = bool(every) and (i % every == every - 1)
            out.append({"t": _hm(m), "walkin": walk})
            i += 1
    return out


def _legacy_name(n: str) -> str:
    return (n or "").lower().removeprefix("dr.").removeprefix("dr ").strip()


def occupied(db: Session, s: Store, d: PartnerUser, date: str, exclude: str = "") -> dict[str, int]:
    t = now()
    rows = db.scalars(select(Appointment).where(Appointment.store_id == s.id, Appointment.status.in_(OCCUPY), Appointment.id != exclude,
                                                (Appointment.slot_date == date) | ((Appointment.slot_date == "") & (Appointment.date == date)))).all()
    n = _legacy_name(d.name)
    out: dict[str, int] = {}
    for a in rows:
        if a.status == "held" and a.held_until < t:
            continue
        if a.doctor_id and a.doctor_id != d.id:
            continue
        if not a.doctor_id and _legacy_name(a.doctor) not in ("", n):
            continue
        k = (a.slot_time or a.time or "")[:5]
        out[k] = out.get(k, 0) + 1
    return out


def day_slots(db: Session, s: Store, d: PartnerUser, date: str, exclude: str = "") -> dict:
    c = op_cfg(s)
    cap = max(1, int(c["perSlot"]))
    taken = occupied(db, s, d, date, exclude)
    cutoff = now() + 30 * 60                     # nothing in the next half hour: nobody makes it in time
    rows = []
    for g in grid(s, d, date):
        if g["walkin"]:
            continue
        free = taken.get(g["t"], 0) < cap and _epoch(date, g["t"]) > cutoff
        rows.append({"t": g["t"], "free": free})
    m = [x for x in rows if x["t"] < "14:00"]
    e = [x for x in rows if x["t"] >= "14:00"]
    return {"date": date, "morning": m, "evening": e, "left": sum(x["free"] for x in rows), "leave": on_leave(d, date)}


def is_free(db: Session, s: Store, d: PartnerUser, date: str, hm: str, exclude: str = "") -> bool:
    return any(x["t"] == hm and x["free"] for x in (lambda ds: ds["morning"] + ds["evening"])(day_slots(db, s, d, date, exclude)))


def doctor_for(db: Session, s: Store, ref: str) -> PartnerUser | None:
    if not ref:
        return None
    d = db.get(PartnerUser, ref)
    if d and d.store_id == s.id and d.role == "doctor" and d.active:
        return d
    n = _legacy_name(ref)
    for x in db.scalars(select(PartnerUser).where(PartnerUser.store_id == s.id, PartnerUser.role == "doctor", PartnerUser.active == True)).all():  # noqa: E712
        if _legacy_name(x.name) == n:
            return x
    return None


def new_code(db: Session) -> str:
    while True:
        c = "".join(secrets.choice(CODE_CHARS) for _ in range(6))
        if not db.scalar(select(Appointment.id).where(Appointment.pass_code == c)):
            return c


def _key() -> bytes:
    return (os.getenv("SECRET_KEY") or "dev").encode()


def pass_payload(a: Appointment) -> str:
    sig = hmac.new(_key(), f"uhp|{a.id}|{a.pass_code}".encode(), hashlib.sha256).hexdigest()[:12]
    return f"UHP1.{a.id}.{a.pass_code}.{sig}"


def find_pass(db: Session, store_id: str, code: str) -> Appointment | None:
    code = (code or "").strip()
    if code.upper().startswith("UHP1."):
        parts = code.split(".")
        if len(parts) != 4:
            return None
        a = db.get(Appointment, parts[1])
        if not a or a.pass_code != parts[2].upper() or not hmac.compare_digest(pass_payload(a), f"UHP1.{parts[1]}.{parts[2].upper()}.{parts[3]}"):
            return None
    else:
        c = "".join(ch for ch in code.upper() if ch in CODE_CHARS)
        if len(c) != 6:
            return None
        a = db.scalar(select(Appointment).where(Appointment.pass_code == c))
    return a if a and a.store_id == store_id else None


# ---- money -----------------------------------------------------------------------------------------------------------
def online_on() -> bool:
    return bool(os.getenv("RAZORPAY_KEY_ID") and os.getenv("RAZORPAY_KEY_SECRET"))


def terms(a: Appointment, s: Store | None, t: int | None = None) -> dict:
    """What comes back if the family cancels now."""
    c = op_cfg(s)
    t = t or now()
    when = a.slot_date or a.date
    hm = (a.slot_time or a.time or "09:00")[:5]
    try:
        at = _epoch(when, hm)
    except Exception:
        at = t + 86400
    paid = a.fee if a.pay == "paid" else 0
    if at - t >= int(c["freeCancelH"]) * 3600:
        pct, why = 100, f"Free until {int(c['freeCancelH'])} hours before"
    elif t < at:
        pct, why = int(c["lateRefundPct"]), f"Less than {int(c['freeCancelH'])} hours before: {int(c['lateRefundPct'])}% back"
    else:
        pct, why = 0, "The visit time has passed"
    return {"pct": pct, "amount": round(paid * pct / 100), "paid": paid, "why": why, "canMove": at - t >= int(c["freeCancelH"]) * 3600}


def refund(db: Session, a: Appointment, amount: int, reason: str) -> None:
    """Give money back through Razorpay. Recorded as refund_pending first, so a refund Razorpay could not take is
    retried by the clock (retry_refunds) and shown on the desk until it goes through."""
    if amount <= 0 or a.pay != "paid":
        return
    a.refund, a.pay = amount, "refund_pending"
    _send_refund(a, reason)


def _send_refund(a: Appointment, reason: str = "") -> bool:
    """Ask Razorpay for whatever of a.refund has not gone back yet. Safe to repeat: it reads what Razorpay already
    refunded first, so an earlier attempt that worked but whose answer was lost is not paid out a second time."""
    if a.pay != "refund_pending" or not a.pay_ref or not online_on():
        return False
    try:
        from . import payments as RZ
        done = RZ.refunded_paise(a.pay_ref)
        left = int(a.refund) * 100 - done
        if left > 0:
            RZ.refund(a.pay_ref, left / 100, {"appointment": a.id, "reason": (reason or "refund")[:60]})
        a.pay = "refunded"
        return True
    except Exception as e:
        print("[opbook] refund not sent yet, kept pending:", a.id, str(e)[:160], flush=True)
        return False


def retry_refunds(db: Session, limit: int = 20) -> int:
    """Refunds Razorpay could not take at the time: try them again (from the clock, once a minute)."""
    from .inbox import notify
    sent = 0
    for a in db.scalars(select(Appointment).where(Appointment.pay == "refund_pending").order_by(Appointment.updated).limit(limit)).all():
        if _send_refund(a, "retry"):
            sent += 1
            notify(db, a.household_id, "appointment", f"₹{a.refund:,} refund sent", "It reaches the same UPI, card or bank in 5–7 working days.",
                   {"appointment": a.id}, a.member_id or "", "/app")
    return sent


def cancel(db: Session, a: Appointment, by_hospital: bool = False, reason: str = "") -> dict:
    from .inbox import notify
    s = db.get(Store, a.store_id)
    tm = terms(a, s)
    amount = a.fee if (by_hospital and a.pay == "paid") else tm["amount"]
    a.status, a.updated = ("declined" if by_hospital else "cancelled"), now()
    if reason:
        a.note = reason[:300]
    refund(db, a, amount, reason or ("hospital cancelled" if by_hospital else "family cancelled"))
    if by_hospital:
        notify(db, a.household_id, "appointment", f"{s.name if s else 'The hospital'} cancelled your visit",
               (reason or "The doctor is not available.") + (f" ₹{amount:,} is on its way back to you." if amount else " Book another time in the app."),
               {"appointment": a.id, "status": a.status}, a.member_id or "", "/app",
               wa=("WA_TEMPLATE_VISIT", ["the hospital cancelled it" + (f". ₹{amount:,} is on its way back to you" if amount else ". Please book another time")]))
    return {"refund": amount, **tm}


def book(db: Session, h, s: Store, d: PartnerUser, date: str, hm: str, member: str, member_name: str, why: str, kind: str = "visit",
         pay_now: bool = False, priority: str = "") -> Appointment:
    """Book a free slot at once. Locks the doctor's row so the check and the insert cannot interleave."""
    c = op_cfg(s)
    if not date or len(date) != 10 or not hm:
        raise HTTPException(400, "Choose a day and a time.")
    try:
        when = _epoch(date, hm[:5])
    except Exception:
        raise HTTPException(400, "Choose a day and a time.")
    if when > now() + (int(c["aheadDays"]) + 1) * 86400:
        raise HTTPException(400, f"Bookings open {int(c['aheadDays'])} days ahead.")
    db.get(PartnerUser, d.id, with_for_update=True)
    if on_leave(d, date):
        raise HTTPException(409, f"{d.name} is not seeing patients that day. Choose another day or doctor.")
    if not is_free(db, s, d, date, hm[:5]):
        raise HTTPException(409, "That time was just taken. Choose another.")
    dup = db.scalar(select(Appointment).where(Appointment.household_id == h.id, Appointment.member_id == (member or "")[:32], Appointment.doctor_id == d.id,
                                              (Appointment.slot_date == date), Appointment.status.in_(("confirmed", "rescheduled"))))
    if dup:
        raise HTTPException(409, f"Already booked with {d.name} that day at {dup.slot_time}. Move that booking instead.")
    fee = (d.video_fee if kind == "video" else d.fee) or 0
    # A visit booked in the app is paid through Urban Health (founder's rule, 13 Dec 2026): whenever online payment
    # is live, the fee is taken at booking. Paying at the desk is for walk-ins and people the desk books itself.
    paying = fee > 0 and online_on()
    a = Appointment(household_id=h.id, member_id=(member or "")[:32], member_name=(member_name or "")[:80], store_id=s.id, kind="video" if kind == "video" else "visit",
                    date=date, time=hm[:5], why=(why or "")[:160], doctor=d.name or "", doctor_id=d.id, fee=fee,
                    status="held" if paying else "confirmed", slot_date=date, slot_time=hm[:5], pay="due" if paying else ("desk" if fee else ""),
                    held_until=now() + HOLD_S if paying else 0, pass_code=new_code(db), priority=priority if priority in PRIORITY and priority != "emergency" else "")
    db.add(a)
    db.flush()
    return a


def settle(db: Session, a: Appointment, payment_id: str) -> None:
    """Razorpay says the fee is paid: the held slot becomes a confirmed booking (even if the hold ran out, as long as
    the slot is still free; otherwise the money goes straight back)."""
    from .inbox import notify
    if a.pay in ("paid", "refund_pending", "refunded"):
        return
    a.pay, a.pay_ref, a.updated = "paid", payment_id[:48], now()
    # The payment can land after the clock released the hold (a slow UPI app), or after the family cancelled with
    # Checkout still open. A released hold is booked again if the slot is still free; anything else that is not an
    # open booking any more gets the whole fee back. Never "Booked" for a visit that is not booked.
    released = a.status == "cancelled" and (a.note or "") == RELEASED
    if a.status == "held" or released:
        s = db.get(Store, a.store_id)
        d = db.get(PartnerUser, a.doctor_id)
        if (a.status == "held" and a.held_until >= now()) or (s and d and is_free(db, s, d, a.slot_date, a.slot_time, exclude=a.id)):
            a.status, a.held_until = "confirmed", 0
            if released:
                a.note = ""
        else:
            a.status = "cancelled"
            refund(db, a, a.fee, "slot gone before payment arrived")
            notify(db, a.household_id, "appointment", "That slot was taken while you paid", f"₹{a.fee:,} is on its way back. Book another time in the app.",
                   {"appointment": a.id}, a.member_id or "", "/app")
            return
    elif a.status not in ("confirmed", "rescheduled"):
        refund(db, a, a.fee, f"paid after the booking was {a.status}")
        notify(db, a.household_id, "appointment", "This visit was already closed", f"Your payment arrived after the booking was {a.status}. ₹{a.fee:,} is on its way back.",
               {"appointment": a.id}, a.member_id or "", "/app")
        return
    notify(db, a.household_id, "appointment", f"Booked · {a.doctor}", f"{_nice(a.slot_date, a.slot_time)}. Fee paid. Show your pass at the hospital.",
           {"appointment": a.id, "status": a.status}, a.member_id or "", "/app",
           wa=("WA_TEMPLATE_VISIT", [f"it is booked for {_nice(a.slot_date, a.slot_time)} and the fee is paid. Show the pass in the app at the desk"]))


def _nice(date: str, hm: str) -> str:
    try:
        return _ist(_epoch(date, hm)).strftime("%a %d %b, %I:%M %p").replace(" 0", " ")
    except Exception:
        return f"{date} {hm}"


def json_extra(db: Session, a: Appointment) -> dict:
    s = db.get(Store, a.store_id)
    tm = terms(a, s)
    return {"doctorId": a.doctor_id or "", "fee": a.fee or 0, "pay": a.pay or "", "refund": a.refund or 0, "heldUntil": a.held_until or 0,
            "passCode": a.pass_code if a.status in ("confirmed", "rescheduled") else "", "priority": a.priority or "", "checkedIn": a.checked_in or 0,
            "rating": a.rating, "terms": tm, "payOnline": online_on()}


# ---- check-in at the desk or kiosk --------------------------------------------------------------------------------------
def check_in(db: Session, a: Appointment, priority: str = "", doctor: str = "", by_desk: bool = False) -> Token:
    """The patient is here: one token in the doctor's queue, carrying their priority. A priority the desk chose is
    marked "desk"; one the patient declared (when booking, or at the kiosk) is marked "self", so the desk sees it
    and can confirm or clear it. Both are called first: turning someone away at the door is worse than a check."""
    from .inbox import notify
    from .queue import today
    day = today()
    if (a.slot_date or a.date) != day:
        raise HTTPException(409, f"This booking is for {_nice(a.slot_date or a.date, a.slot_time or a.time or '09:00')}, not today.")
    if a.status not in ("confirmed", "rescheduled", "missed"):
        raise HTTPException(409, {"held": "The fee for this booking hasn't been paid yet.", "cancelled": "This booking was cancelled.",
                                  "declined": "The hospital cancelled this booking.", "done": "This visit is already over."}.get(a.status, "This booking can't be checked in."))
    have = db.scalar(select(Token).where(Token.appt_id == a.id, Token.day == day))
    if have:
        return have
    d = db.get(PartnerUser, doctor or a.doctor_id) if (doctor or a.doctor_id) else None
    if not d:
        s = db.get(Store, a.store_id)
        d = doctor_for(db, s, a.doctor) if s else None
    if not d or d.store_id != a.store_id:
        raise HTTPException(400, "Choose the doctor for this patient.")
    pr = priority if priority in PRIORITY else (a.priority or "")
    src = ("desk" if by_desk and priority in PRIORITY else "self") if pr else ""
    last = db.scalar(select(func.max(Token.number)).where(Token.store_id == a.store_id, Token.doctor_id == d.id, Token.day == day)) or 0
    t = Token(store_id=a.store_id, doctor_id=d.id, household_id=a.household_id, member_id=a.member_id or "", member=a.member_name or "Patient",
              why=(a.why or "")[:160], day=day, number=last + 1, kind="appointment", appt_id=a.id, state="waiting", created=now(), priority=pr,
              priority_src=src, paid="online" if a.pay == "paid" else "")
    db.add(t)
    a.checked_in, a.updated = now(), now()
    if a.status == "missed":
        a.status = "confirmed"
    db.flush()
    notify(db, a.household_id, "appointment", f"Checked in · token {t.number}", f"{d.name or 'The doctor'} will call you. Watch the screen or your phone.",
           {"token": t.id, "number": t.number}, a.member_id or "", "/app",
           wa=("WA_TEMPLATE_QUEUE", [str(t.number), "you are checked in. We will message you when your turn is close"]))
    return t


# ---- doctor on leave -------------------------------------------------------------------------------------------------
def affected(db: Session, s: Store, d: PartnerUser, date: str) -> list[Appointment]:
    return db.scalars(select(Appointment).where(Appointment.store_id == s.id, Appointment.status.in_(("confirmed", "rescheduled", "held")),
                                                Appointment.slot_date == date, (Appointment.doctor_id == d.id) | ((Appointment.doctor_id == "") & (Appointment.doctor == d.name)))
                      .order_by(Appointment.slot_time)).all()


def reassign(db: Session, s: Store, d: PartnerUser, date: str, to: PartnerUser | None) -> dict:
    """Move every booking on a leave day to another doctor at the same time where they are free; cancel and refund the rest."""
    from .inbox import notify
    moved, cancelled = 0, 0
    for a in affected(db, s, d, date):
        if to and is_free(db, s, to, date, a.slot_time, exclude=a.id):
            a.doctor_id, a.doctor, a.updated = to.id, to.name or "", now()
            a.note = f"{d.name} is on leave. {to.name} will see you at the same time."
            notify(db, a.household_id, "appointment", f"Your doctor changed · {to.name}",
                   f"{d.name} is on leave on {_nice(date, a.slot_time)}. {to.name} ({to.specialty or 'doctor'}) will see you at the same time. "
                   "If you'd rather not, cancel in the app for a full refund.", {"appointment": a.id}, a.member_id or "", "/app",
                   wa=("WA_TEMPLATE_VISIT", [f"a different doctor will see you at the same time, {_nice(date, a.slot_time)}. You can cancel for a full refund"]))
            moved += 1
        else:
            cancel(db, a, by_hospital=True, reason=f"{d.name} is on leave that day.")
            cancelled += 1
    return {"moved": moved, "cancelled": cancelled}


# ---- the clock ---------------------------------------------------------------------------------------------------------
def tick(db: Session) -> dict:
    """Release unpaid holds, mark no-shows, and ask for a rating after a visit."""
    from .inbox import notify
    t = now()
    rel = db.query(Appointment).filter(Appointment.status == "held", Appointment.held_until < t - 60, Appointment.pay != "paid").all()
    for a in rel:
        a.status, a.pay, a.updated = "cancelled", "", t
        a.note = RELEASED
    missed = 0
    day = _ist(t).strftime("%Y-%m-%d")
    yday = (_ist(t) - timedelta(days=1)).strftime("%Y-%m-%d")
    for a in db.scalars(select(Appointment).where(Appointment.status.in_(("confirmed", "rescheduled")), Appointment.kind == "visit",
                                                  Appointment.slot_date.in_((day, yday)), Appointment.checked_in == 0, Appointment.slot_time != "")).all():
        s = db.get(Store, a.store_id)
        try:
            due = _epoch(a.slot_date, a.slot_time) + int(op_cfg(s)["noShowMin"]) * 60
        except Exception:
            continue
        if t < due:
            continue
        if db.scalar(select(Token.id).where(Token.appt_id == a.id)):
            a.checked_in = a.checked_in or t
            continue
        a.status, a.updated = "missed", t
        missed += 1
        notify(db, a.household_id, "appointment", "We missed you today", f"Your visit with {a.doctor} wasn't checked in. Book the next free time in the app, or call the OP desk.",
               {"appointment": a.id, "status": "missed"}, a.member_id or "", "/app",
               wa=("WA_TEMPLATE_VISIT", ["it was not checked in today. Book the next free time in the app"]))
    asked = 0
    for tk in db.scalars(select(Token).where(Token.state == "done", Token.appt_id != "", Token.done_at > t - 6 * 3600, Token.done_at < t - 30 * 60)).all():
        a = db.get(Appointment, tk.appt_id)
        if not a or a.status == "done":
            continue
        a.status, a.updated = "done", t
        notify(db, a.household_id, "appointment", f"How was your visit with {a.doctor}?", "Two taps help other families choose. Only the hospital sees comments.",
               {"appointment": a.id, "rate": 1}, a.member_id or "", "/app")
        asked += 1
    return {"released": len(rel), "missed": missed, "asked": asked, "refunds": retry_refunds(db)}


# ---- API: families -----------------------------------------------------------------------------------------------------
r = APIRouter(prefix="/api/v1/appointments")


def _fam(db: Session, aid: str, key: str | None) -> Appointment:
    from .routes import household
    h = household(db, key, create=False)
    a = db.get(Appointment, aid)
    if not h or not a or a.household_id != h.id:
        raise HTTPException(404)
    return a


class MoveIn(BaseModel):
    date: str = Field(..., min_length=10, max_length=10)
    time: str = Field(..., min_length=4, max_length=5)
    doctor: str = ""


@r.post("/{aid}/move")
def move(aid: str, b: MoveIn, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    from .inbox import appt_json
    a = _fam(db, aid, x_dokko_key)
    s = db.get(Store, a.store_id)
    if a.status not in ("confirmed", "rescheduled", "held"):
        raise HTTPException(409, "Only an upcoming booking can be moved.")
    if not terms(a, s)["canMove"]:
        raise HTTPException(409, f"Less than {op_cfg(s)['freeCancelH']} hours to go. Call the OP desk to change it.")
    d = doctor_for(db, s, b.doctor or a.doctor_id or a.doctor)
    if not d:
        raise HTTPException(400, "Choose a doctor.")
    db.get(PartnerUser, d.id, with_for_update=True)
    if not is_free(db, s, d, b.date, b.time[:5], exclude=a.id):
        raise HTTPException(409, "That time was just taken. Choose another.")
    a.slot_date, a.slot_time, a.date, a.time = b.date, b.time[:5], b.date, b.time[:5]
    if d.id != a.doctor_id:
        a.doctor_id, a.doctor = d.id, d.name or ""
    a.status = "confirmed" if a.status != "held" else "held"
    a.updated = now()
    return appt_json(db, a)


@r.get("/{aid}/terms")
def get_terms(aid: str, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    a = _fam(db, aid, x_dokko_key)
    return terms(a, db.get(Store, a.store_id))


@r.get("/{aid}/pass.svg")
def pass_svg(aid: str, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    import qrcode
    import qrcode.image.svg
    a = _fam(db, aid, x_dokko_key)
    if a.status not in ("confirmed", "rescheduled") or not a.pass_code:
        raise HTTPException(404)
    img = qrcode.make(pass_payload(a), image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=1)
    buf = io.BytesIO()
    img.save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "private, no-store"})


class RateIn(BaseModel):
    stars: int = Field(..., ge=1, le=5)
    tags: list[str] = []
    note: str = Field("", max_length=400)


@r.post("/{aid}/rate")
def rate(aid: str, b: RateIn, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    a = _fam(db, aid, x_dokko_key)
    if a.status not in ("done",) and not a.checked_in:
        raise HTTPException(409, "You can rate a visit once it's over.")
    first = a.rating is None
    a.rating, a.rating_tags, a.rating_note, a.updated = b.stars, [t[:30] for t in b.tags[:6]], b.note.strip()[:400], now()
    d = db.get(PartnerUser, a.doctor_id) if a.doctor_id else None
    if d and first:
        d.rating = round(((d.rating or 0) * (d.rating_n or 0) + b.stars) / ((d.rating_n or 0) + 1), 2)
        d.rating_n = (d.rating_n or 0) + 1
    s = db.get(Store, a.store_id)
    if s and first:
        s.rating = round(((s.rating or 0) * (s.rating_n or 0) + b.stars) / ((s.rating_n or 0) + 1), 2)
        s.rating_n = (s.rating_n or 0) + 1
    return {"ok": True}


# ---- API: the hospital desk -------------------------------------------------------------------------------------------
pr = APIRouter(prefix="/api/partner/hos")


from .hosdesk import desk_me  # noqa: E402


class OpIn(BaseModel):
    slotMin: int = Field(10, ge=5, le=60)
    perSlot: int = Field(1, ge=1, le=10)
    walkinPct: int = Field(30, ge=0, le=90)
    pay: str = Field("optional", pattern="^(off|optional|required)$")
    freeCancelH: int = Field(2, ge=0, le=48)
    lateRefundPct: int = Field(50, ge=0, le=100)
    noShowMin: int = Field(30, ge=10, le=180)
    aheadDays: int = Field(7, ge=1, le=60)


@pr.get("/op")
def get_op(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    s = db.get(Store, u.store_id)
    return {**op_cfg(s), "online": online_on(), "canChange": u.role in ("owner", "manager")}


@pr.put("/op")
def put_op(b: OpIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    if u.role not in ("owner", "manager"):
        raise HTTPException(403, "Only the owner or a manager changes booking rules.")
    s = db.get(Store, u.store_id)
    s.profile = {**(s.profile or {}), "op": {**op_cfg(s), **b.model_dump(), "instant": True}}
    return {**op_cfg(s), "online": online_on(), "canChange": True}


class PassIn(BaseModel):
    code: str = Field(..., min_length=4, max_length=80)
    priority: str = ""


@pr.post("/pass")
def scan(b: PassIn, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    from .auth import limit
    from .queue import token_json
    limit(request, f"pass:{u.store_id}", 120, 600)
    a = find_pass(db, u.store_id, b.code)
    if not a:
        raise HTTPException(404, "No booking here with that pass. Check the code, or add them as a walk-in.")
    t = check_in(db, a, b.priority if (b.priority in PRIORITY) else "", by_desk=True)
    j = token_json(db, t, counter=True)
    j["appointment"] = {"id": a.id, "name": a.member_name, "time": a.slot_time, "doctor": a.doctor, "paid": a.pay == "paid", "fee": a.fee}
    return j


@pr.get("/leave/{did}/{date}")
def leave_check(did: str, date: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    s = db.get(Store, u.store_id)
    d = db.get(PartnerUser, did)
    if not d or d.store_id != s.id or d.role != "doctor":
        raise HTTPException(404)
    rows = affected(db, s, d, date)
    others = []
    for o in db.scalars(select(PartnerUser).where(PartnerUser.store_id == s.id, PartnerUser.role == "doctor", PartnerUser.active == True, PartnerUser.id != d.id)).all():  # noqa: E712
        if on_leave(o, date) or not sessions(o, date):
            continue
        fits = sum(1 for a in rows if is_free(db, s, o, date, a.slot_time, exclude=a.id))
        others.append({"id": o.id, "name": o.name, "specialty": o.specialty or "", "fits": fits, "same": (o.specialty or "") == (d.specialty or "")})
    others.sort(key=lambda x: (not x["same"], -x["fits"]))
    return {"bookings": [{"id": a.id, "name": a.member_name or "Patient", "time": a.slot_time, "paid": a.pay == "paid", "fee": a.fee} for a in rows], "doctors": others}


class LeaveIn(BaseModel):
    date: str = Field(..., min_length=10, max_length=10)
    to: str = ""


@pr.post("/leave/{did}")
def leave_move(did: str, b: LeaveIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    if u.role not in ("owner", "manager") and u.id != did:
        raise HTTPException(403, "Only the owner, a manager or the doctor can do this.")
    s = db.get(Store, u.store_id)
    d = db.get(PartnerUser, did)
    if not d or d.store_id != s.id or d.role != "doctor":
        raise HTTPException(404)
    to = db.get(PartnerUser, b.to) if b.to else None
    if to and (to.store_id != s.id or to.role != "doctor"):
        raise HTTPException(400, "Choose a doctor from this hospital.")
    return reassign(db, s, d, b.date, to)


@pr.post("/appointments/{aid}/cancel")
def desk_cancel(aid: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(desk_me)):
    a = db.get(Appointment, aid)
    if not a or a.store_id != u.store_id:
        raise HTTPException(404)
    if a.status not in ("confirmed", "rescheduled", "held", "requested"):
        raise HTTPException(409, "This booking is already closed.")
    return cancel(db, a, by_hospital=True, reason="The hospital had to cancel this visit.")


# ---- API: the kiosk at the entrance -----------------------------------------------------------------------------------
kr = APIRouter(prefix="/api/kiosk")


def _kiosk_store(db: Session, token: str) -> Store:
    s = db.scalar(select(Store).where(Store.board_token == token)) if token and len(token) >= 16 else None
    if not s or not s.active:
        raise HTTPException(404, "This kiosk isn't set up. Ask the desk to open it again from Hall display.")
    return s


@kr.get("/{token}")
def kiosk_info(token: str, db: Session = Depends(get_db, scope="function")):
    s = _kiosk_store(db, token)
    return {"name": s.name, "area": s.area}


@kr.post("/{token}/checkin")
def kiosk_checkin(token: str, b: PassIn, request: Request, db: Session = Depends(get_db, scope="function")):
    from .auth import limit
    from .queue import ahead_of
    limit(request, f"kiosk:{token[:12]}", 60, 300)
    s = _kiosk_store(db, token)
    a = find_pass(db, s.id, b.code)
    if not a:
        raise HTTPException(404, "We couldn't find that booking. Please go to the OP desk.")
    t = check_in(db, a, b.priority if b.priority in ("senior", "pregnant", "disability") else "")
    d = db.get(PartnerUser, t.doctor_id)
    room = ((d.timings or {}).get("room") if d else "") or ""
    first = (a.member_name or "").split(" ")[0]
    return {"number": t.number, "doctor": d.name if d else "", "room": room, "name": first, "paid": a.pay == "paid", "fee": a.fee,
            "ahead": ahead_of(db, t)}
