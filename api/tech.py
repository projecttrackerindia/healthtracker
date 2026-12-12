"""The technician's side of a lab booking: today's jobs, setting off, arriving, collecting.

A booking used to go straight from "confirmed" to "collected" with nobody attached to it, which is why the
family's old status line said "Phlebotomist assigned" when no phlebotomist had been. The lab now assigns a
named person, and that person's phone drives the rest of the job.

The screens this serves are built for someone between houses on a scooter: four of them, big targets, nothing
that needs two hands or a good connection. Everything here is therefore small, idempotent where it can be, and
safe to retry — a tap that times out and is tapped again must not break the job.
"""
from __future__ import annotations

import re
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.db import get_db
from api.inbox import notify
from api.models import Order, PartnerUser, Store, TrackPing, now
from api.partner import me, my_store

r = APIRouter(prefix="/api/partner/tech")

# While the agent is travelling. Outside this window nothing is written and nothing is served.
LIVE_STATES = ("en_route", "arrived")
TRAIL_KEEP = 24 * 3600          # the trail is swept this long after the job is done
PING_MAX_AGE = 300              # a position older than this is not "live", it is history


def _tech(u: PartnerUser = Depends(me)) -> PartnerUser:
    """Only a technician's own sign-in reaches these endpoints. A lab owner uses the console."""
    if u.role not in ("tech", "owner", "delivery"):
        raise HTTPException(403, "This is the technician and rider app.")
    if u.must_change:
        # The lab handed this password across a counter and it is written on a slip somewhere. Behind here are
        # families' addresses and phone numbers, so the slip stops being a way in before the addresses appear.
        raise HTTPException(403, "Choose your own password before you start.")
    return u


def _job(db: Session, u: PartnerUser, oid: str) -> Order:
    o = db.get(Order, oid)
    if not o or o.store_id != u.store_id:
        raise HTTPException(404, "job not found")
    if u.role == "tech" and o.agent_id != u.id:
        raise HTTPException(403, "This job is assigned to someone else.")
    if u.role == "delivery":
        # A rider sees the shop's packed bags; the first one to set off with a bag owns that delivery.
        if o.kind != "medicine" or (o.courier or "") == "uh":
            raise HTTPException(404, "job not found")
        if o.agent_id and o.agent_id != u.id:
            raise HTTPException(403, "Another rider has this delivery.")
    return o


def _rider_mode(db: Session, u: PartnerUser) -> bool:
    """Riders work a pharmacy's deliveries; technicians a lab's home visits. The owner sees whichever their shop does."""
    if u.role == "delivery":
        return True
    if u.role == "tech":
        return False
    s = db.get(Store, u.store_id)
    return bool(s and s.kind == "pharmacy")


def is_live(o: Order) -> bool:
    """Someone is travelling to this door right now (the only time a position is written or shown)."""
    return o.status in LIVE_STATES or (o.kind == "medicine" and o.status == "out")


# Which tube each test goes in, so the technician scans one per colour and samples never get mixed.
TUBES = [("Grey", "#8E8E93", r"(?i)glucose|sugar|fbs|ppbs|glu_"),
         ("Purple", "#5E5CE6", r"(?i)cbc|blood count|hba1c|esr|haemoglobin|hemoglobin|platelet|wbc|\bhb\b"),
         ("Blue", "#0071E3", r"(?i)\bpt\b|inr|coag|aptt"),
         ("Urine cup", "#FFCC00", r"(?i)urine"),
         ("Red top", "#E0382B", r".")]


def tubes_for(items: list) -> list[dict]:
    import re as _re
    out: list[dict] = []
    for i in items or []:
        name = f"{i.get('name', '')} {i.get('code', '')}"
        tube = next(t for t in TUBES if _re.search(t[2], name))
        x = next((x for x in out if x["tube"] == tube[0]), None)
        if not x:
            out.append({"tube": tube[0], "color": tube[1], "tests": [i.get("name") or i.get("code")]})
        else:
            x["tests"].append(i.get("name") or i.get("code"))
    order = [t[0] for t in TUBES]
    return sorted(out, key=lambda x: order.index(x["tube"]) if x["tube"] != "Red top" else -1)


def _last_note(db: Session, o: Order) -> str:
    """What the last technician here wrote for the next one ('thin veins, left arm worked'), same person, same lab."""
    q = select(Order).where(Order.store_id == o.store_id, Order.household_id == o.household_id, Order.kind == "lab",
                            Order.id != o.id, Order.done_at.is_not(None))
    if o.member_id:
        q = q.where(Order.member_id == o.member_id)
    for prev in db.scalars(q.order_by(Order.done_at.desc()).limit(3)).all():
        n = next((x.get("note") for x in reversed(prev.timeline or []) if x.get("s") == "collected" and x.get("note")), "")
        if n:
            return n
    return ""


def _slot_at(o: Order) -> int | None:
    from api.booking import slot_time
    return slot_time(o.slot or "")


def _day_of(o: Order) -> str:
    """today | later | overdue, in India's day. A job without a parsable slot is today's work."""
    import datetime as _dt
    from api.network import IST as _IST
    t = _slot_at(o)
    if not t:
        return "today"
    d = _dt.datetime.fromtimestamp(t, _IST).date()
    today_ = _dt.datetime.now(_IST).date()
    return "today" if d == today_ else "later" if d > today_ else "overdue"


def job_json(db: Session, o: Order) -> dict:
    """What the technician's (or rider's) screen needs, and nothing else about the family.

    The same rule as the partner portal: the full address and the family's phone appear on the visit day, or once
    the job is under way. Before that the area and PIN are enough to plan, and the phone is masked."""
    if o.kind == "medicine":
        return _delivery_json(db, o)
    a = o.addr or {}
    from api.routes import needs_fasting
    from api.seed import TESTS
    fast = next(({"t": x.get("t"), "since": x.get("since", "")} for x in reversed(o.timeline or []) if x.get("s") == "fasting_ok"), None)
    tat = max([TESTS.get(str(i.get("code") or "").lower(), (0, 0, 24, 0))[2] for i in (o.items or [])] or [24])
    return {
        "fasting": needs_fasting(o), "fastOk": fast, "tubes": tubes_for(o.items or []), "lastNote": _last_note(db, o),
        "reportHours": tat, "sampleId": o.sample_id or "", "codeNeeded": bool(o.door_code),
        "id": o.id, "status": o.status, "slot": o.slot, "member": o.member,
        "tests": [i.get("name") or i.get("code") for i in (o.items or [])],
        "address": o.address or ", ".join(x for x in [a.get("line1"), a.get("area"), a.get("city")] if x),
        "landmark": a.get("landmark", ""), "pin": a.get("pin", ""), "area": a.get("area", ""),
        "lat": a.get("lat"), "lng": a.get("lng"),
        "phone": a.get("phone", ""),          # so they can call the family from the doorstep
        "startedAt": o.started_at, "arrivedAt": o.arrived_at, "doneAt": o.done_at,
        "kind": "lab", "slotAt": _slot_at(o), "day": _day_of(o), "addrHidden": False,
        "ops": _ops(o),
    } | _hide(o)


def _hide(o: Order) -> dict:
    """Before the visit day (and before the job is under way) only the area, the PIN and a masked phone."""
    from api.booking import _mask_phone, _visit_day
    if _visit_day(o) or o.status in ("en_route", "arrived", "out", "collected", "delivered"):
        return {}
    a = o.addr or {}
    return {"address": ", ".join(x for x in (a.get("area"), a.get("city"), a.get("pin")) if x) or "Shown on the visit day",
            "landmark": "", "phone": "", "phoneMasked": _mask_phone(a.get("phone", "")), "addrHidden": True,
            # about a kilometre: enough to plan a day, never a door
            "lat": round(float(a["lat"]), 2) if a.get("lat") else None, "lng": round(float(a["lng"]), 2) if a.get("lng") else None}


def _ops(o: Order) -> list[str]:
    """The client action ids already applied to this job, so a queued tap that is sent twice is applied once."""
    return [str(x["op"]) for x in (o.timeline or []) if x.get("op")][-20:]


def _delivery_json(db: Session, o: Order) -> dict:
    """A rider's stop: where the bag is, where it goes, what to collect at the door."""
    a = o.addr or {}
    s = db.get(Store, o.store_id)
    reached = next((x.get("t") for x in reversed(o.timeline or []) if x.get("s") == "reached"), None)
    return {
        "kind": "medicine", "id": o.id, "status": o.status, "slot": o.slot or "", "slotAt": None, "day": "today",
        "member": o.member or a.get("name") or "", "items": [{"name": i.get("name"), "qty": i.get("qty", 1)} for i in (o.items or [])],
        "tests": [f"{i.get('name')}" + (f" ×{i.get('qty')}" if (i.get("qty") or 1) > 1 else "") for i in (o.items or [])],
        "cold": any("insulin" in str(i.get("name", "")).lower() or "vaccin" in str(i.get("name", "")).lower() for i in (o.items or [])),
        "cod": (o.payment or "cod") == "cod", "total": o.total or 0, "fasting": False, "tubes": [],
        "address": o.address or ", ".join(x for x in [a.get("line1"), a.get("area"), a.get("city")] if x),
        "landmark": a.get("landmark", ""), "pin": a.get("pin", ""), "area": a.get("area", ""), "lat": a.get("lat"), "lng": a.get("lng"),
        "phone": a.get("phone", ""), "codeNeeded": bool(o.door_code), "addrHidden": False,
        "pickup": {"name": s.name, "lat": s.lat, "lng": s.lng, "address": s.address or s.area} if s else None,
        "startedAt": o.started_at, "arrivedAt": reached, "doneAt": o.done_at, "ops": _ops(o),
    }


@r.get("/jobs")
def jobs(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_tech)):
    """Today's work. Open jobs first, because that is what the person is looking for."""
    if _rider_mode(db, u):
        return _rider_jobs(db, u)
    q = select(Order).where(Order.store_id == u.store_id, Order.kind == "lab",
                            Order.status.in_(("assigned", "en_route", "arrived")))
    if u.role == "tech":
        q = q.where(Order.agent_id == u.id)
    rows = db.scalars(q.order_by(Order.created).limit(50)).all()
    # The job in hand stays at the top. A list that reorders itself the moment somebody taps Start is the kind
    # of thing that makes a person on a scooter open the wrong job. Then by the slot's real time, not its text
    # ("Mon 9 Dec · 10:00 AM" sorts after "Mon 9 Dec · 7:00 AM" as text).
    rank = {"en_route": 0, "arrived": 0, "assigned": 1}
    rows.sort(key=lambda o: (rank.get(o.status, 2), _slot_at(o) or o.created or 0, o.created or 0))
    # Today's numbers for the top of the screen, and the samples already in the bag.
    import datetime as _dt
    from api.network import IST as _IST
    day0 = int(_dt.datetime.now(_IST).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    dq = select(Order).where(Order.store_id == u.store_id, Order.kind == "lab", Order.done_at >= day0)
    if u.role == "tech":
        dq = dq.where(Order.agent_id == u.id)
    done = db.scalars(dq.order_by(Order.done_at.desc())).all()
    pay = getattr(u, "fee", 0) or 0
    if not pay:
        # No per-visit pay set by the lab: the home-collection fee the family paid is what the visit earns.
        st = db.get(Store, u.store_id)
        pay = int(getattr(st, "collection_fee", 0) or 0) if st else 0
    wk = select(Order).where(Order.store_id == u.store_id, Order.kind == "lab", Order.done_at >= day0 - 6 * 86400)
    if u.role == "tech":
        wk = wk.where(Order.agent_id == u.id)
    week: dict[str, int] = {}
    for o in db.scalars(wk).all():
        k = _dt.datetime.fromtimestamp(o.done_at, _IST).strftime("%Y-%m-%d")
        week[k] = week.get(k, 0) + 1
    later = sum(1 for o in rows if _day_of(o) == "later")
    return {"mode": "tech", "jobs": [job_json(db, o) for o in rows], "today": {"done": len(done), "total": len(done) + len(rows) - later, "earned": len(done) * pay},
            "serverT": now(),
            "perVisit": pay, "week": [{"day": k, "visits": v, "earned": v * pay} for k, v in sorted(week.items())],
            "samples": [{"id": o.id, "member": o.member, "sampleId": o.sample_id or "", "tests": [i.get("name") for i in (o.items or [])],
                         "at": o.done_at, "status": o.status, "tubes": [t["tube"] for t in tubes_for(o.items or [])]} for o in done]}


def _rider_jobs(db: Session, u: PartnerUser) -> dict:
    """A pharmacy's packed bags waiting for a rider, and the ones this rider is out with."""
    import datetime as _dt
    from api.network import IST as _IST
    q = select(Order).where(Order.store_id == u.store_id, Order.kind == "medicine", Order.status.in_(("packing", "out")),
                            Order.courier != "uh")
    rows = [o for o in db.scalars(q.order_by(Order.created).limit(60)).all() if u.role != "delivery" or not o.agent_id or o.agent_id == u.id]
    rows.sort(key=lambda o: (0 if o.status == "out" else 1, o.created or 0))
    day0 = int(_dt.datetime.now(_IST).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    dq = select(Order).where(Order.store_id == u.store_id, Order.kind == "medicine", Order.status == "delivered", Order.done_at >= day0)
    if u.role == "delivery":
        dq = dq.where(Order.agent_id == u.id)
    done = db.scalars(dq.order_by(Order.done_at.desc())).all()
    wk = select(Order).where(Order.store_id == u.store_id, Order.kind == "medicine", Order.status == "delivered", Order.done_at >= day0 - 6 * 86400)
    if u.role == "delivery":
        wk = wk.where(Order.agent_id == u.id)
    week: dict[str, int] = {}
    for o in db.scalars(wk).all():
        k = _dt.datetime.fromtimestamp(o.done_at, _IST).strftime("%Y-%m-%d")
        week[k] = week.get(k, 0) + 1
    return {"mode": "rider", "jobs": [job_json(db, o) for o in rows], "serverT": now(),
            "today": {"done": len(done), "total": len(done) + len(rows), "earned": 0, "cash": sum(o.total or 0 for o in done if (o.payment or "cod") == "cod")},
            "perVisit": 0, "week": [{"day": k, "visits": v, "earned": 0} for k, v in sorted(week.items())],
            "samples": [{"id": o.id, "member": o.member, "sampleId": "", "tests": [i.get("name") for i in (o.items or [])], "at": o.done_at,
                         "status": o.status, "tubes": [], "cod": (o.payment or "cod") == "cod", "total": o.total or 0} for o in done]}


class Move(BaseModel):
    note: str = ""
    code: str = ""
    sample: str = ""
    op: str = ""        # the phone's own id for this tap: a tap queued offline and sent twice is applied once
    at: int = 0         # when it was tapped on the phone, if that was earlier than now (sent from the outbox)


# Where each job can be, in order. A queued "on my way" that reaches the server after the job has already been
# marked arrived (sent twice, or sent late) is old news, not an error.
RANK = {"lab": {"assigned": 0, "en_route": 1, "arrived": 2, "collected": 3, "processing": 4, "ready": 5},
        "medicine": {"packing": 0, "out": 1, "delivered": 2}}


def _replayed(db: Session, o: Order, body: Move, to: str) -> dict | None:
    """The answer for a tap that has already been applied, or None when it is new."""
    op = re.sub(r"[^A-Za-z0-9_-]", "", body.op or "")[:40]
    if op and any(x.get("op") == op for x in (o.timeline or [])):
        return {**job_json(db, o), "replayed": True}
    if o.status in ("cancelled", "refunded"):
        raise HTTPException(409, "This job was cancelled. You don't need to go.")
    rk = RANK.get(o.kind, {})
    if to in rk and o.status in rk and rk[o.status] > rk[to]:
        return {**job_json(db, o), "stale": True}
    return None


def _stamp(o: Order, body: Move) -> None:
    """Put the op id (and the phone's own time, when it was tapped offline) on the step just written."""
    op = re.sub(r"[^A-Za-z0-9_-]", "", body.op or "")[:40]
    if not o.timeline:
        return
    last = dict(o.timeline[-1])
    if op:
        last["op"] = op
    if body.at and now() - 12 * 3600 < body.at < now() - 30:
        last["tapped"] = int(body.at)       # when it happened at the door; "t" stays the server's own time
    o.timeline = o.timeline[:-1] + [last]


def _advance(db: Session, o: Order, to: str, u: PartnerUser, family: str) -> dict:
    """One place where a technician moves a job, so the timeline, the stamps and the family notice cannot
    drift apart. Idempotent: tapping twice is a tap, not an error."""
    from api.partner import LABEL, NEXT_LAB

    if o.status == to:
        return job_json(db, o)
    if to not in NEXT_LAB.get(o.status, []):
        raise HTTPException(400, f"Cannot go from '{LABEL.get(o.status, o.status)}' to '{LABEL.get(to, to)}'.")
    o.status = to
    t = now()
    if to == "en_route":
        o.started_at = t
    elif to == "arrived":
        o.arrived_at = t
    elif to == "collected":
        o.done_at = t
    o.timeline = (o.timeline or []) + [{"s": to, "t": t, "by": u.email or u.phone, "role": "tech"}]
    s = db.get(Store, o.store_id)
    notify(db, o.household_id, "order", f"{s.name if s else 'Lab'}: {LABEL.get(to, to)}", family,
           {"order": o.id, "status": to, "kind": "lab", "track": to in LIVE_STATES}, o.member_id or "", "/app")
    return job_json(db, o)


def _rider_out(db: Session, o: Order, u: PartnerUser, body: Move) -> dict:
    """The rider picked the bag up and set off: the family's live map turns on."""
    if o.status != "packing":
        raise HTTPException(400, "This bag isn't packed yet. Ask the pharmacist.")
    from api.dispatch import family_line
    o.status, o.started_at = "out", now()
    if u.role == "delivery" or not o.agent_id:
        o.agent_id = u.id
    o.timeline = (o.timeline or []) + [{"s": "out", "t": now(), "by": u.email or u.phone, "role": "rider"}]
    _stamp(o, body)
    s = db.get(Store, o.store_id)
    fl = family_line(o, s) if s else None
    notify(db, o.household_id, "order", fl[0] if fl else "Out for delivery", fl[1] if fl else "Your medicines are on the way.",
           {"order": o.id, "status": "out", "kind": "medicine", "track": True}, o.member_id or "", "/app")
    return job_json(db, o)


@r.post("/jobs/{oid}/start")
def start(oid: str, body: Move, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_tech)):
    """Setting off. This is what turns the family's live map on, so it is also the moment the technician's
    position starts being shared — and they are told so on this screen, not in terms nobody reads."""
    o = _job(db, u, oid)
    if o.kind == "medicine":
        return _replayed(db, o, body, "out") or _rider_out(db, o, u, body)
    done = _replayed(db, o, body, "en_route")
    if done:
        return done
    out = _advance(db, o, "en_route", u, "Your technician is on the way. Track them in the app.")
    _stamp(o, body)
    return {**out, "ops": _ops(o)}


@r.post("/jobs/{oid}/arrived")
def arrived(oid: str, body: Move, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_tech)):
    """Reached the door. From "assigned" this walks through "on the way" first, so one tap at the gate works."""
    o = _job(db, u, oid)
    if o.kind == "medicine":
        done = _replayed(db, o, body, "out")
        if done and done.get("replayed"):
            return done
        if o.status == "packing":
            _rider_out(db, o, u, Move())
        if o.status != "out":
            return job_json(db, o)
        if not any(x.get("s") == "reached" for x in (o.timeline or [])):
            o.arrived_at = now()
            o.timeline = (o.timeline or []) + [{"s": "reached", "t": now(), "by": u.email or u.phone, "role": "rider"}]
            _stamp(o, body)
            notify(db, o.household_id, "order", "Your rider is at the door", "Keep your doorstep code ready.",
                   {"order": o.id, "status": "out", "kind": "medicine", "track": True}, o.member_id or "", "/app")
        return job_json(db, o)
    done = _replayed(db, o, body, "arrived")
    if done:
        return done
    if o.status == "assigned":
        _advance(db, o, "en_route", u, "Your technician is on the way. Track them in the app.")
    out = _advance(db, o, "arrived", u, "Your technician has arrived.")
    _stamp(o, body)
    return {**out, "ops": _ops(o)}


@r.post("/jobs/{oid}/collected")
def collected(oid: str, body: Move, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_tech)):
    """Sample taken. The trail stops here and the report clock starts."""
    o = _job(db, u, oid)
    if o.kind != "lab":
        raise HTTPException(400, "Use Delivered for a medicine order.")
    done = _replayed(db, o, body, "collected")
    if done:
        return done
    from api.booking import check_door
    check_door(o, body.code, body.sample)
    out = _advance(db, o, "collected", u, "Sample collected. Your report will arrive in the app.")
    note = body.note.strip()[:200]
    if note and o.timeline and o.timeline[-1].get("s") == "collected":
        # kept for the next visit to this person by this lab: "thin veins; left arm worked first time"
        o.timeline = o.timeline[:-1] + [{**o.timeline[-1], "note": note}]
    _stamp(o, body)
    return {**out, "ops": _ops(o)}


@r.post("/jobs/{oid}/delivered")
def delivered(oid: str, body: Move, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_tech)):
    """Handed over at the door, against the family's 4-digit doorstep code. The trail stops here."""
    o = _job(db, u, oid)
    if o.kind != "medicine":
        raise HTTPException(400, "Use Sample collected for a home visit.")
    done = _replayed(db, o, body, "delivered")
    if done:
        return done
    if o.status == "packing":
        _rider_out(db, o, u, Move())
    if o.status != "out":
        raise HTTPException(400, "This order is not out for delivery.")
    from api.booking import check_door
    check_door(o, body.code, "")
    o.status, o.done_at = "delivered", now()
    o.timeline = (o.timeline or []) + [{"s": "delivered", "t": now(), "by": u.email or u.phone, "role": "rider",
                                        **({"note": body.note.strip()[:200]} if body.note.strip() else {})}]
    _stamp(o, body)
    s = db.get(Store, o.store_id)
    from api.dispatch import family_line
    fl = family_line(o, s) if s else None
    notify(db, o.household_id, "order", fl[0] if fl else "Delivered", fl[1] if fl else "Delivered. Rate the pharmacy in Orders.",
           {"order": o.id, "status": "delivered", "kind": "medicine", "store": s.name if s else ""}, o.member_id or "", "/app")
    return job_json(db, o)


class Ping(BaseModel):
    lat: float
    lng: float
    accuracy: float = 0
    heading: float | None = None


@r.post("/jobs/{oid}/ping")
def ping(oid: str, body: Ping, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_tech)):
    """Where the technician is. Accepted only while they are actually travelling — a job that has not started
    or is already collected writes nothing, so a phone left running cannot keep broadcasting someone."""
    o = _job(db, u, oid)
    if not is_live(o):
        return {"ok": True, "tracking": False}
    if not (-90 <= body.lat <= 90 and -180 <= body.lng <= 180):
        raise HTTPException(400, "bad position")
    db.add(TrackPing(order_id=o.id, lat=body.lat, lng=body.lng, accuracy=body.accuracy, heading=body.heading, at=now()))
    db.query(TrackPing).filter(TrackPing.at < int(time.time()) - TRAIL_KEEP).delete()
    return {"ok": True, "tracking": True}


def track_for_family(db: Session, o: Order) -> dict:
    """What the family's map gets. Each shape below is true; none of them is a stationary pin pretending to be
    live, which reads as broken and is worse than an honest gap."""
    if not is_live(o):
        return {"live": False, "state": o.status}
    rows = db.scalars(select(TrackPing).where(TrackPing.order_id == o.id)
                      .order_by(TrackPing.id.desc()).limit(2)).all()
    if not rows:
        return {"live": False, "state": o.status, "why": "not sharing yet"}
    last = rows[0]
    age = int(time.time()) - last.at
    pts = [{"lat": x.lat, "lng": x.lng, "at": x.at} for x in reversed(rows)]
    return {"live": age < PING_MAX_AGE, "state": o.status, "ageS": age, "points": pts,
            "lat": last.lat, "lng": last.lng, "heading": last.heading}



# ---- the bell (board "Technician app · today") ---------------------------------------------------------------------------
@r.get("/alerts")
def alerts(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_tech)):
    """What changed on this person's visits in the last two days: newly given to them, taken away or cancelled,
    the family confirming fasting, a new time. Read from the orders themselves, so nothing can be missed or invented."""
    t0 = int(time.time()) - 2 * 86400
    rider = _rider_mode(db, u)
    q = select(Order).where(Order.store_id == u.store_id, Order.kind == ("medicine" if rider else "lab"))
    if u.role == "tech":
        q = q.where(Order.agent_id == u.id)
    if rider:
        q = q.where(Order.courier != "uh")
    out = []
    for o in db.scalars(q.order_by(Order.created.desc()).limit(80)).all():
        who = (o.member or "").split(" ")[0] or "A family"
        if rider and u.role == "delivery" and o.agent_id and o.agent_id != u.id:
            continue
        for e in o.timeline or []:
            t, k = e.get("t") or 0, e.get("s")
            if t < t0:
                continue
            msg = {"assigned": (f"New visit · {who}", ", ".join(str(i.get("name")) for i in (o.items or [])[:3])),
                   "fasting_ok": (f"{who} is fasting", "Confirmed in the app"),
                   "rescheduled": (f"{who} chose a new time", str(o.slot or "")),
                   "cancelled": (f"{who}'s visit was cancelled", "You don't need to go"),
                   "rerun": (f"{who}'s sample needs a repeat", "The lab will tell you when"),
                   **({"packing": (f"Bag ready for pickup · {who}", f"{len(o.items or [])} item{'s' if len(o.items or []) != 1 else ''} at the counter"),
                       "cancelled": (f"{who}'s order was cancelled", "Bring the bag back to the counter" if o.agent_id else "Don't pick it up")} if rider else {})}.get(k)
            if msg:
                out.append({"t": t, "order": o.id, "title": msg[0], "sub": msg[1], "kind": k})
    return {"alerts": sorted(out, key=lambda x: -x["t"])[:30]}
