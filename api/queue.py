"""The OP queue: one doctor, one day, a list of people in the order they arrived.

Walk-ins are most of Indian outpatient care and they are not appointments. There is no slot, only an order
of arrival and a number called out across a waiting room. So the model is the number, restarted at 1 for
each doctor each day, exactly as every OP counter in the country already works — and a family with a
confirmed appointment joins the same queue when they arrive, because one list the counter can see beats two
it has to reconcile in its head.

The wait estimate is the one place this could easily lie. It is computed from how long this doctor has
actually taken today, and when there is not enough of the day behind us to say, it says so rather than
inventing a number. A wrong "10 minutes" is worse than no estimate: it is the reason people stop watching
the screen and crowd the door.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import get_db
from .inbox import notify
from .models import Appointment, Household, PartnerUser, QueueLate, Store, Token, now

r = APIRouter(prefix="/api/v1")           # the family's side
pr = APIRouter(prefix="/api/partner")     # the counter's side
IST = timezone(timedelta(hours=5, minutes=30))

OPEN_STATES = ("waiting", "called", "in")
# Below this many finished consultations we have not seen enough of the doctor's day to estimate from it.
MIN_SAMPLE = 3
# A long first consultation of the morning should not set the expectation for the whole queue.
SAMPLE_KEEP = 8


def today() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d")


def doctor_of(db: Session, store_id: str, doctor_id: str) -> PartnerUser:
    d = db.get(PartnerUser, doctor_id)
    if not d or d.store_id != store_id or d.role != "doctor" or not d.active:
        raise HTTPException(404, "That doctor is not seeing patients here.")
    return d


def pace(db: Session, store_id: str, doctor_id: str, day: str) -> int | None:
    """Median minutes per consultation for this doctor today, or None when the day is too young to say."""
    rows = db.scalars(select(Token).where(Token.store_id == store_id, Token.doctor_id == doctor_id,
                                          Token.day == day, Token.state == "done")
                      .order_by(Token.done_at.desc()).limit(SAMPLE_KEEP)).all()
    spans = [t.done_at - t.started_at for t in rows if t.done_at and t.started_at and t.done_at > t.started_at]
    if len(spans) < MIN_SAMPLE:
        return None
    spans.sort()
    mid = spans[len(spans) // 2]
    return max(1, round(mid / 60))


def _rank(p: str) -> int:
    from .opbook import rank
    return rank(p)


def ahead_of(db: Session, t: Token) -> int:
    """How many people are still in front. Counts the one in the room, because they are, and anyone waiting with a
    priority (an emergency, a senior, a pregnant patient, a person with a disability), because they go first."""
    rows = db.scalars(select(Token).where(Token.store_id == t.store_id, Token.doctor_id == t.doctor_id, Token.day == t.day,
                                          Token.state.in_(OPEN_STATES), Token.id != t.id)).all()
    me = (_rank(t.priority), t.number)
    return sum(1 for x in rows if x.state in ("called", "in") or (_rank(x.priority), x.number) < me)


NEAR = 3     # "your turn is close" once this many or fewer are in front


def tell(db: Session, t: Token, title: str, body: str, wa_text: str, state: str = "") -> None:
    """One queue update: to the family's phones (and their WhatsApp, if they opted in), or, for a walk-in who said
    yes at the counter, straight to the mobile they gave. Never a name, doctor or reason: only the number."""
    from . import whatsapp as WA
    wa = ("WA_TEMPLATE_QUEUE", [str(t.number), wa_text])
    if t.household_id:
        notify(db, t.household_id, "appointment", title, body, {"token": t.id, "number": t.number, **({"state": state} if state else {})},
               t.member_id or "", "/app", wa=wa)
    elif t.wa and t.phone:
        WA.send_template(t.phone, wa[0], wa[1])


def near(db: Session, store_id: str, doctor_id: str, day: str) -> int:
    """After the queue moves: tell each person once when NEAR or fewer are left in front, so they can wait outside
    or step out for tea without missing their turn."""
    from .models import ReminderSent
    n = 0
    for x in db.scalars(select(Token).where(Token.store_id == store_id, Token.doctor_id == doctor_id, Token.day == day, Token.state == "waiting")).all():
        a = ahead_of(db, x)
        if a > NEAR or db.get(ReminderSent, f"qnear:{x.id}"):
            continue
        db.add(ReminderSent(key=f"qnear:{x.id}"))
        say = "you are next. Please be ready near the consulting room" if a == 0 else \
              f"{a} {'person is' if a == 1 else 'people are'} ahead of you. Please come back to the waiting area"
        tell(db, x, f"Token {x.number}: your turn is close", say[0].upper() + say[1:] + ".", say)
        n += 1
    return n


def late_of(db: Session, store_id: str, doctor_id: str, day: str) -> dict | None:
    x = db.scalar(select(QueueLate).where(QueueLate.store_id == store_id, QueueLate.doctor_id == doctor_id, QueueLate.day == day))
    return {"min": x.minutes, "t": x.t} if x and x.minutes > 0 else None


def token_json(db: Session, t: Token, *, counter: bool = False) -> dict:
    d = db.get(PartnerUser, t.doctor_id)
    out = {"id": t.id, "number": t.number, "state": t.state, "day": t.day, "kind": t.kind,
           "member": t.member, "memberId": t.member_id or "", "why": t.why, "created": t.created, "appointment": t.appt_id or "",
           "doctor": (d.name or "") if d else "", "doctorId": t.doctor_id,
           "calledAt": t.called_at, "startedAt": t.started_at, "doneAt": t.done_at, "priority": t.priority or "",
           "prioritySrc": t.priority_src or ""}
    if counter:
        from .models import VisitShare
        out["phone"] = t.phone
        out["householdId"] = t.household_id
        out["waitedMin"] = max(0, round((now() - t.created) / 60))
        out["vitals"] = t.vitals or None
        out["paid"] = t.paid or ""
        out["shared"] = bool(t.household_id and db.get(VisitShare, t.id))
        return out
    from .models import VisitShare
    out["memberId"] = t.member_id or ""
    out["shared"] = bool(db.get(VisitShare, t.id))     # the family's summary is open to the doctor for this visit
    ahead = ahead_of(db, t) if t.state == "waiting" else 0
    p = pace(db, t.store_id, t.doctor_id, t.day)
    out["ahead"] = ahead
    # Stated only when the day itself supports it. "We will know once a few people have been through" is a
    # better thing to show a waiting room than a confident number nobody can keep to.
    out["waitMin"] = ahead * p if (p and t.state == "waiting") else None
    out["pacing"] = bool(p)
    # who is in the room now: the board the waiting room watches
    out["serving"] = db.scalar(select(func.max(Token.number)).where(
        Token.store_id == t.store_id, Token.doctor_id == t.doctor_id, Token.day == t.day, Token.state.in_(("called", "in", "done")))) or 0
    s = db.get(Store, t.store_id)
    out["store"] = {"name": s.name, "area": s.area or "", "phone": s.phone or "", "lat": s.lat, "lng": s.lng} if s else None
    out["late"] = late_of(db, t.store_id, t.doctor_id, t.day)
    if out["late"] and out["waitMin"] is not None:
        out["waitMin"] += out["late"]["min"]
    return out


# ---- the family joins ------------------------------------------------------------------------------------------------
class JoinIn(BaseModel):
    store: str
    doctor: str
    member: str = ""
    memberId: str = ""
    phone: str = ""
    why: str = ""
    appointment: str = ""
    priority: str = ""
    wa: bool = False      # the counter asked the walk-in, and they said yes to token updates on WhatsApp


def household(db: Session, key: str | None) -> Household:
    h = db.scalar(select(Household).where(Household.key == (key or "")))
    if not h:
        raise HTTPException(400, "missing household key")
    return h


@r.post("/queue")
def join(body: JoinIn, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    """Take a number. One live token per person per doctor per day, so a family tapping twice in a waiting
    room does not end up behind themselves."""
    from .auth import limit

    limit(request, "queue", 20, 600)
    h = household(db, x_dokko_key)
    s = db.get(Store, body.store)
    if not s or not s.active or s.kind != "hospital":
        raise HTTPException(404, "That clinic is not taking patients here.")
    d = doctor_of(db, s.id, body.doctor)
    if not d.verified:
        raise HTTPException(400, "This doctor's registration is still being checked.")
    day = today()
    mine = db.scalar(select(Token).where(Token.household_id == h.id, Token.doctor_id == d.id,
                                         Token.day == day, Token.state.in_(OPEN_STATES),
                                         Token.member_id == (body.memberId or "")))
    if mine:
        return token_json(db, mine)

    appt = None
    if body.appointment:
        appt = db.get(Appointment, body.appointment)
        if not appt or appt.household_id != h.id or appt.store_id != s.id:
            raise HTTPException(404, "appointment not found")
        if appt.status == "held":
            raise HTTPException(409, "The fee for this booking hasn't been paid yet.")
        if appt.status not in ("confirmed", "rescheduled", "missed"):
            raise HTTPException(409, {"cancelled": "This booking was cancelled. Join as a walk-in instead.",
                                      "declined": "The hospital cancelled this booking. Join as a walk-in instead.",
                                      "done": "This visit is already over."}.get(appt.status, "This booking can't join the queue."))
        if (appt.slot_date or appt.date) != day:
            raise HTTPException(409, "This booking is for another day.")

    last = db.scalar(select(func.max(Token.number)).where(Token.store_id == s.id, Token.doctor_id == d.id,
                                                          Token.day == day)) or 0
    t = Token(store_id=s.id, doctor_id=d.id, household_id=h.id, member_id=body.memberId or "",
              member=(body.member or "")[:80], phone=(body.phone or "")[:20], why=(body.why or "")[:160],
              day=day, number=last + 1, kind="appointment" if appt else "walkin",
              appt_id=appt.id if appt else "", state="waiting", created=now(), priority=(appt.priority or "") if appt else "",
              priority_src="self" if appt and appt.priority else "",
              paid="online" if appt and appt.pay == "paid" else "")
    if appt:
        appt.checked_in = now()
    db.add(t)
    db.flush()
    return token_json(db, t)


@r.get("/queue/{tid}")
def my_token(tid: str, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key)
    t = db.get(Token, tid)
    if not t or t.household_id != h.id:
        raise HTTPException(404)
    return token_json(db, t)


@r.get("/queue")
def my_tokens(request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key)
    rows = db.scalars(select(Token).where(Token.household_id == h.id, Token.day == today(),
                                          Token.state.in_(OPEN_STATES)).order_by(Token.created)).all()
    # a token says who is at which clinic today: only for those who may read that person's records (as visits and orders)
    from .auth import current_user
    from .people import order_allowed
    u = current_user(request, db)
    return {"tokens": [token_json(db, t) for t in rows if order_allowed(db, u, t.member_id)]}


@r.post("/queue/{tid}/leave")
def leave(tid: str, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    """They gave up, or came another day. Freeing the place keeps everybody else's estimate honest."""
    h = household(db, x_dokko_key)
    t = db.get(Token, tid)
    if not t or t.household_id != h.id:
        raise HTTPException(404)
    if t.state in ("done", "skipped"):
        return token_json(db, t)
    t.state, t.done_at = "skipped", now()
    return token_json(db, t)


# ---- the counter -----------------------------------------------------------------------------------------------------
from .partner import me as partner_me  # noqa: E402  (imported here to keep partner.py's own imports acyclic)


def _counter(u: PartnerUser = Depends(partner_me)) -> PartnerUser:
    """Anybody working the counter can run the queue — the receptionist calls the numbers, not the doctor."""
    if u.role not in ("owner", "staff", "doctor"):
        raise HTTPException(403, "This is the OP counter.")
    return u


@pr.get("/doctors")
def doctors(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_counter)):
    """Who is seeing patients here, with how many are waiting for each."""
    rows = db.scalars(select(PartnerUser).where(PartnerUser.store_id == u.store_id,
                                                PartnerUser.role == "doctor").order_by(PartnerUser.name)).all()
    day = today()
    out = []
    for d in rows:
        waiting = db.scalar(select(func.count(Token.id)).where(
            Token.doctor_id == d.id, Token.day == day, Token.state == "waiting")) or 0
        inroom = db.scalar(select(Token).where(Token.doctor_id == d.id, Token.day == day,
                                               Token.state.in_(("called", "in"))))
        out.append({"id": d.id, "name": d.name or d.email, "specialty": d.specialty or "",
                    "regNo": d.reg_no or "", "verified": bool(d.verified), "active": d.active,
                    "waiting": waiting, "paceMin": pace(db, u.store_id, d.id, day),
                    "withNow": inroom.number if inroom else None})
    return {"doctors": out, "day": day}


@pr.get("/queue")
def counter_queue(doctor: str = "", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_counter)):
    """Today's list for one doctor. A doctor signing in sees their own without having to pick."""
    did = doctor or (u.id if u.role == "doctor" else "")
    if not did:
        raise HTTPException(400, "Choose a doctor.")
    d = doctor_of(db, u.store_id, did)
    day = today()
    rows = db.scalars(select(Token).where(Token.store_id == u.store_id, Token.doctor_id == d.id,
                                          Token.day == day).order_by(Token.number)).all()
    live = [t for t in rows if t.state in OPEN_STATES]
    return {"doctor": {"id": d.id, "name": d.name or d.email, "specialty": d.specialty or ""},
            "day": day, "paceMin": pace(db, u.store_id, d.id, day),
            "waiting": sum(1 for t in live if t.state == "waiting"),
            "seen": sum(1 for t in rows if t.state == "done"),
            "late": late_of(db, u.store_id, d.id, day),
            "tokens": [token_json(db, t, counter=True) for t in rows]}


class LateIn(BaseModel):
    doctor: str
    minutes: int


@pr.post("/queue/late")
def set_late(body: LateIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_counter)):
    """The doctor is running late: every family still waiting is told the new time, once. 0 clears it."""
    d = doctor_of(db, u.store_id, body.doctor)
    day, m = today(), max(0, min(240, int(body.minutes)))
    x = db.scalar(select(QueueLate).where(QueueLate.store_id == u.store_id, QueueLate.doctor_id == d.id, QueueLate.day == day))
    if not x:
        x = QueueLate(store_id=u.store_id, doctor_id=d.id, day=day)
        db.add(x)
    x.minutes, x.t = m, now()
    db.flush()
    told = 0
    if m:
        s = db.get(Store, u.store_id)
        for t in db.scalars(select(Token).where(Token.store_id == u.store_id, Token.doctor_id == d.id, Token.day == day, Token.state == "waiting")).all():
            if t.household_id or (t.wa and t.phone):
                tell(db, t, f"{d.name or 'The doctor'} is running {m} min late",
                     f"{s.name if s else 'The clinic'} · token {t.number}. Your turn moves by about {m} minutes.",
                     f"the doctor is running about {m} minutes late, so your turn moves by about that much")
                told += 1
    return {"late": late_of(db, u.store_id, d.id, day), "told": told}


NEXT_STATE = {"waiting": "called", "called": "in", "in": "done"}
MOVE_LABEL = {"called": "Called", "in": "With the doctor", "done": "Seen", "skipped": "Skipped"}


def _move(db: Session, t: Token, to: str, u: PartnerUser, check_near: bool = True) -> dict:
    s = db.get(Store, t.store_id)
    if t.state == to:
        return token_json(db, t, counter=True)
    t.state = to
    stamp = now()
    if to == "called":
        t.called_at = stamp
        tell(db, t, f"{s.name if s else 'Clinic'}: token {t.number} called", "Please come to the consulting room.",
             "it is your turn now. Please go to the consulting room", to)
    elif to == "in":
        t.started_at = stamp
    elif to == "done":
        t.done_at = stamp
        from .visit import drop_share
        drop_share(db, t.id)       # what the family shared for this visit goes with it
        if not t.started_at:
            t.started_at = t.called_at or stamp
    elif to == "skipped":
        t.done_at = stamp
        from .visit import drop_share
        drop_share(db, t.id)
        tell(db, t, f"{s.name if s else 'Clinic'}: token {t.number} was passed over",
             "You were not at the room when your number came up. Ask at the counter to be put back in.",
             "you were not at the room when it was called. Ask at the counter to be put back in", to)
    if check_near:
        db.flush()
        near(db, t.store_id, t.doctor_id, t.day)
    return token_json(db, t, counter=True)


def _token(db: Session, u: PartnerUser, tid: str) -> Token:
    t = db.get(Token, tid)
    if not t or t.store_id != u.store_id:
        raise HTTPException(404, "token not found")
    if u.role == "doctor" and t.doctor_id != u.id:
        raise HTTPException(403, "That token is in another doctor's queue.")
    return t


class MoveIn(BaseModel):
    to: str


@pr.post("/queue/{tid}/move")
def move(tid: str, body: MoveIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_counter)):
    """Call, start, finish or pass over. Only forwards, except skip, which is available at any open state."""
    t = _token(db, u, tid)
    to = body.to
    if to == "skipped":
        if t.state in ("done", "skipped"):
            raise HTTPException(400, "That one is already finished.")
        return _move(db, t, "skipped", u)
    if to != NEXT_STATE.get(t.state):
        raise HTTPException(400, f"From '{t.state}' the next step is "
                                 f"'{NEXT_STATE.get(t.state, 'nothing')}', not '{to}'.")
    return _move(db, t, to, u)


@pr.post("/queue/next")
def call_next(doctor: str = "", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_counter)):
    """Finish whoever is in the room and call the next number, in one tap — which is the whole job at an OP
    counter and should not be two."""
    did = doctor or (u.id if u.role == "doctor" else "")
    if not did:
        raise HTTPException(400, "Choose a doctor.")
    d = doctor_of(db, u.store_id, did)
    day = today()
    cur = db.scalar(select(Token).where(Token.doctor_id == d.id, Token.day == day,
                                        Token.state.in_(("called", "in"))).order_by(Token.number))
    if cur:
        _move(db, cur, "done", u, check_near=False)   # the next number is called just below; one message, not "you're next" then "your turn"
    waiting = db.scalars(select(Token).where(Token.doctor_id == d.id, Token.day == day, Token.state == "waiting")).all()
    nxt = min(waiting, key=lambda x: (_rank(x.priority), x.number)) if waiting else None
    if not nxt:
        return {"called": None, "finished": cur.id if cur else None, "waiting": 0}
    out = _move(db, nxt, "called", u)
    db.flush()      # the count below must see the two states just changed, not the ones before
    left = db.scalar(select(func.count(Token.id)).where(Token.doctor_id == d.id, Token.day == day,
                                                        Token.state == "waiting")) or 0
    return {"called": out, "finished": cur.id if cur else None, "waiting": left}


@pr.post("/queue/add")
def counter_add(body: JoinIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_counter)):
    """Somebody who walked in and is not on the app. Most of a morning's queue, in most clinics.

    No household is attached. The number is written on a slip and called in the room, which is how it already
    works; if the person gives a mobile and says yes when the counter asks, their token updates (your turn is
    close, called, doctor late) also go to that number on WhatsApp."""
    d = doctor_of(db, u.store_id, body.doctor or "")
    if not (body.member or "").strip():
        raise HTTPException(400, "A name, so the room can call them by it.")
    day = today()
    last = db.scalar(select(func.max(Token.number)).where(Token.store_id == u.store_id,
                                                          Token.doctor_id == d.id, Token.day == day)) or 0
    t = Token(store_id=u.store_id, doctor_id=d.id, household_id="", member=body.member.strip()[:80],
              phone=(body.phone or "")[:20], why=(body.why or "")[:160], day=day, number=last + 1,
              kind="walkin", state="waiting", created=now(),
              priority=body.priority if body.priority in ("emergency", "senior", "pregnant", "disability") else "",
              priority_src="desk" if body.priority in ("emergency", "senior", "pregnant", "disability") else "",
              wa=bool(body.wa and len(re.sub(r"\D", "", body.phone or "")) >= 10))
    db.add(t)
    db.flush()
    if t.wa:
        a = ahead_of(db, t)
        tell(db, t, "", "", "you are next in the queue" if a == 0 else
             f"you are in the queue with {a} {'person' if a == 1 else 'people'} ahead. We will message you when your turn is close")
    return token_json(db, t, counter=True)


# ---- the screen in the waiting room ----------------------------------------------------------------------------------
# A television on a wall, signed in once with a token in its URL. It shows numbers and doctors, never patient
# names: a waiting room is a public place, the token is shareable by its nature, and a name on a wall beside
# a specialty says more about somebody than they agreed to.
@pr.post("/board-token")
def board_token(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_counter)):
    """Make, or replace, the link the waiting-room screen opens. Replacing it blanks the old screen, which is
    the point: it is how a clinic takes back a link that walked out of the building."""
    import secrets

    if u.role != "owner":
        raise HTTPException(403, "Only the owner sets up the waiting-room screen.")
    s = db.get(Store, u.store_id)
    if not s:
        raise HTTPException(404)
    s.board_token = secrets.token_urlsafe(18)[:32]
    return {"token": s.board_token, "url": f"/counter?t={s.board_token}"}


@pr.get("/board-token")
def get_board_token(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_counter)):
    s = db.get(Store, u.store_id)
    tok = s.board_token if s else ""
    return {"token": tok, "url": f"/counter?t={tok}" if tok else ""}


@r.get("/board/{token}")
def board(token: str, db: Session = Depends(get_db, scope="function")):
    """What the screen draws. Public by token, read-only, and deliberately thin."""
    if len(token or "") < 16:
        raise HTTPException(404)
    s = db.scalar(select(Store).where(Store.board_token == token, Store.active == True))  # noqa: E712
    if not s:
        raise HTTPException(404, "This screen is no longer linked to a clinic.")
    day = today()
    docs = db.scalars(select(PartnerUser).where(PartnerUser.store_id == s.id, PartnerUser.role == "doctor",
                                                PartnerUser.active == True).order_by(PartnerUser.name)).all()  # noqa: E712
    out = []
    for d in docs:
        rows = db.scalars(select(Token).where(Token.doctor_id == d.id, Token.day == day,
                                              Token.state.in_(OPEN_STATES)).order_by(Token.number)).all()
        if not rows:
            continue
        now_ = next((t for t in rows if t.state in ("called", "in")), None)
        # in the order they will be called: priority first (as call_next does), then by number
        nxt = [t.number for t in sorted((t for t in rows if t.state == "waiting"), key=lambda t: (_rank(t.priority), t.number))][:4]
        lt = late_of(db, s.id, d.id, day)
        out.append({"doctor": d.name or "", "specialty": d.specialty or "", "lateMin": lt["min"] if lt else 0,
                    "room": str((d.timings or {}).get("room") or ""), "calledAt": now_.called_at if now_ else None,
                    "now": now_.number if now_ else None,
                    "calling": bool(now_ and now_.state == "called"),
                    "next": nxt, "waiting": sum(1 for t in rows if t.state == "waiting")})
    return {"store": s.name, "day": day, "t": now(), "rooms": out}
