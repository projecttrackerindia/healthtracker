"""Medicine orders without stock of our own: offer the order to the nearest pharmacy, move on if it does not answer,
and hand it to the Urban Health desk when nobody does.

  placed ──(store accepts = "checking")──▶ packing ──▶ out ──▶ delivered
     │ 3 min, no answer: next nearest pharmacy (up to 3 stores)
     └ still nobody: "unclaimed" — the admin desk phones shops and assigns one, or the store accepts but has no rider
       and Urban Health picks the sealed, billed bag up ("courier = uh"). We never sell or stock medicine ourselves.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .admin import me as admin_me, log
from .db import get_db, session
from .booking import km
from .models import Admin, Order, PartnerUser, Store
from .models import now

OFFER_S = 45           # kept for older callers; the real window is host.window(kind): 45 s medicines, 60 s labs
MAX_STORES = 3         # then the desk takes over
r = APIRouter(prefix="/api/admin/dispatch")


def _here(o: Order):
    a = o.addr or {}
    return (a.get("lat"), a.get("lng")) if a.get("lat") else (None, None)


def candidates(db: Session, o: Order, skip: set[str]) -> list[tuple[float, Store]]:
    from .booking import live, serves
    lat, lng = _here(o)
    pin = (o.addr or {}).get("pin", "")
    out = []
    for s in live(db, "pharmacy"):
        if s.id in skip or not s.delivery:
            continue
        if lat and s.lat is not None:
            d = km((lat, lng), (s.lat, s.lng))
        else:
            d = 99.0
        if serves(s, pin, lat, lng) or d <= 6:
            out.append((round(d, 1), s))
    return sorted(out, key=lambda x: x[0])


def family_line(o: Order, s: Store) -> tuple[str, str] | None:
    """The words on the family's lock screen for each step — short, specific, never alarming."""
    if o.kind != "medicine":
        return None
    eta = f" · arriving in about {max(5, round((o.eta or 0) / 60))} min" if o.eta else ""
    return {
        "checking": (f"{s.name} accepted your order", "A registered pharmacist is checking your prescription."),
        "packing": ("Packing your medicines", f"{s.name} is packing your order."),
        "out": (f"Out for delivery{eta}", f"Keep your doorstep code {o.door_code} ready." if o.door_code else "Your medicines are on the way."),
        "delivered": ("Delivered", "Take care. Rate the pharmacy in Orders."),
    }.get(o.status)


def _notify_store(db: Session, o: Order, s: Store) -> None:
    from .booking import after_order
    code = o.door_code
    after_order(db, o, s)
    o.door_code = code or o.door_code


def tick(db: Session) -> int:
    """Rings that ran out move on. The rules live in host.py (host mode), which also covers lab bookings."""
    from .host import tick as host_tick
    return host_tick(db)


RING_EVERY_S = 5               # rings last 45-60 s, so a 30 s sweep would let one run on for half as long again


def run_minute(seconds: int = 55) -> dict:
    """One minute of dispatch work: rings that ran out move on every few seconds, and once in the minute the OP
    clock runs (unpaid holds, no-shows, rating requests, refund retries). The same function serves the in-process
    loop, Cloud Scheduler (POST /api/v1/tasks/dispatch) and the standby, under one lease, so two of them never run
    at once and moving to IN_PROCESS_LOOPS=0 does not quietly stop orders from moving on."""
    from .opbook import tick as op_tick
    out = {"moved": 0, "op": None}
    try:
        with session() as db:
            out["op"] = op_tick(db)
    except Exception as e:
        print("[opbook] tick failed:", type(e).__name__, str(e)[:200], flush=True)
    end = time.monotonic() + seconds
    while True:
        try:
            with session() as db:
                out["moved"] += tick(db)
        except Exception as e:
            print("[dispatch] tick failed:", type(e).__name__, str(e)[:200], flush=True)
        if time.monotonic() + RING_EVERY_S >= end:
            return out
        time.sleep(RING_EVERY_S)


def start() -> None:
    from .tasks import in_process_loops
    if not in_process_loops():
        return

    def loop():
        from .tasks import _run
        while True:
            try:
                out = _run("dispatch", 58, run_minute)
                if out.get("skipped"):
                    time.sleep(15)       # the scheduler (or another instance) has this minute
            except Exception as e:
                print("[dispatch] minute failed:", type(e).__name__, str(e)[:200], flush=True)
                time.sleep(5)
    threading.Thread(target=loop, name="dispatch", daemon=True).start()


# ---- the desk -------------------------------------------------------------------------------------------------------
def _row(db: Session, o: Order) -> dict:
    a = o.addr or {}
    cands = candidates(db, o, set())
    owner = lambda s: db.scalar(select(PartnerUser).where(PartnerUser.store_id == s.id, PartnerUser.role == "owner", PartnerUser.active == True))  # noqa: E712
    return {"id": o.id, "handover": (o.pack or {}).get("handover", "") if o.courier == "uh" else "", "items": [{"name": i.get("name"), "qty": i.get("qty", 1), "rx": bool(i.get("rx"))} for i in (o.items or [])],
            "total": o.total, "area": a.get("area", ""), "pin": a.get("pin", ""), "since": o.created, "rx": bool(o.rx_files),
            "tried": [db.get(Store, x).name for x in (o.tried or []) if db.get(Store, x)],
            "stores": [{"id": s.id, "name": s.name, "km": d, "phone": s.phone or (owner(s).phone if owner(s) else ""), "area": s.area, "lat": s.lat, "lng": s.lng} for d, s in cands[:8]],
            # where the order is, to about a kilometre: enough to plan on the ops map, never the family's door
            "near": [round(float(a["lat"]), 2), round(float(a["lng"]), 2)] if a.get("lat") and a.get("lng") else None}


@r.get("")
def desk(a: Admin = Depends(admin_me), db: Session = Depends(get_db, scope="function")):
    un = [o for o in db.scalars(select(Order).where(Order.kind.in_(("medicine", "lab")), Order.status == "placed").order_by(Order.created)).all()
          if any(t.get("s") == "unclaimed" for t in (o.timeline or []))]
    norider = db.scalars(select(Order).where(Order.kind == "medicine", Order.status == "packing", Order.courier == "uh")).all()
    return {"unclaimed": [_row(db, o) for o in un], "pickups": [{**_row(db, o), "store": o.store.name if o.store else "", "storeArea": o.store.area if o.store else "",
                                                               "lat": o.store.lat if o.store else None, "lng": o.store.lng if o.store else None} for o in norider]}


class AssignIn(BaseModel):
    store: str
    note: str = ""


@r.post("/{oid}/assign")
def assign(oid: str, b: AssignIn, a: Admin = Depends(admin_me), db: Session = Depends(get_db, scope="function")):
    """The desk phoned a pharmacy and it said yes: give them the order, already accepted."""
    from .inbox import notify
    o = db.get(Order, oid)
    s = db.get(Store, b.store)
    if not o or o.kind not in ("medicine", "lab") or o.status != "placed":
        raise HTTPException(409, "This order is no longer waiting.")
    want = "lab" if o.kind == "lab" else "pharmacy"
    if not s or s.kind != want or not s.active or not s.verified:
        raise HTTPException(400, f"Choose a live {'lab' if want == 'lab' else 'pharmacy'}.")
    from .host import close
    close(db, o, "closed", "desk")
    st = "confirmed" if o.kind == "lab" else "checking"
    o.store_id, o.offered_at, o.accepted_at, o.status = s.id, now(), now(), st
    o.timeline = (o.timeline or []) + [{"s": st, "t": now(), "by": a.email, "note": ("Assigned by Urban Health. " + b.note)[:200]}]
    _notify_store(db, o, s)
    notify(db, o.household_id, "order", f"{s.name} {'confirmed your booking' if o.kind == 'lab' else 'accepted your order'}",
           f"Home collection {o.slot}." if o.kind == "lab" else "A registered pharmacist is checking your prescription.",
           {"order": o.id, "status": st, "kind": o.kind, "store": s.name}, o.member_id or "", "/app")
    log(db, a.email, "dispatch.assign", f"{o.id} → {s.name}")
    return {"ok": True}


@r.post("/{oid}/pickup-done")
def picked(oid: str, a: Admin = Depends(admin_me), db: Session = Depends(get_db, scope="function")):
    """Urban Health collected the sealed, billed bag from the pharmacy and is on the way."""
    from .inbox import notify
    o = db.get(Order, oid)
    if not o or o.status != "packing" or o.courier != "uh":
        raise HTTPException(409, "Nothing to pick up here.")
    o.status, o.started_at = "out", now()
    o.timeline = (o.timeline or []) + [{"s": "out", "t": now(), "by": a.email, "note": "Picked up by Urban Health"}]
    l = family_line(o, o.store)
    notify(db, o.household_id, "order", l[0], l[1], {"order": o.id, "status": "out", "kind": "medicine"}, o.member_id or "", "/app")
    log(db, a.email, "dispatch.pickup", o.id)
    return {"ok": True}


def live(o: Order) -> dict | None:
    """The big card at the top of a medicine order: one headline, one line, a progress fraction and an ETA."""
    if o.kind != "medicine":
        return None
    s = o.store
    tl = o.timeline or []
    st = o.status
    trip = None
    a = o.addr or {}
    if s is not None and s.lat is not None and a.get("lat"):
        trip = km((s.lat, s.lng), (a["lat"], a["lng"]))
    ride = max(8, round((trip or 3) * 3.2 + 4))          # city traffic: ~19 km/h plus parking and stairs
    unclaimed = any(t.get("s") == "unclaimed" for t in tl)
    if st == "placed":
        if unclaimed:
            return {"phase": "finding", "title": "Finding a pharmacy", "sub": "Nearby shops are busy — our team is calling pharmacies for you.", "pct": .12}
        from .host import left, window
        return {"phase": "finding", "title": "Waiting for the pharmacy", "sub": f"{s.name if s else 'A pharmacy'} usually answers within {window('medicine')} seconds.", "pct": .12,
                "left": left(o)}
    if st == "checking":
        return {"phase": "accepted", "title": "Order accepted", "sub": "A registered pharmacist is checking your prescription." if any(i.get("rx") for i in (o.items or [])) and not o.verified_at
                else f"{s.name if s else 'The pharmacy'} is picking your medicines.", "pct": .35, "etaMin": ride + 10}
    if st == "packing":
        return {"phase": "packed", "title": "Packed", "sub": "Waiting for the rider to pick it up." if o.courier != "uh" else "Our rider is on the way to the pharmacy.",
                "pct": .6, "etaMin": ride + 4, "bill": (o.pack or {}).get("bill")}
    if st == "out":
        left = max(1, ride - (now() - (o.started_at or now())) // 60)
        return {"phase": "out", "title": f"Arriving in {left} min" if left > 2 else "Arriving now", "sub": "Out for delivery · keep your doorstep code ready.",
                "pct": .7 + .28 * (1 - left / ride), "etaMin": left}
    if st == "delivered":
        return {"phase": "done", "title": "Delivered", "sub": "Take care. Rate the pharmacy below.", "pct": 1}
    if st == "cancelled":
        return {"phase": "cancelled", "title": "Cancelled", "sub": next((t.get("reason") or t.get("note") or "" for t in reversed(tl) if t.get("s") == "cancelled"), ""), "pct": 0}
    return None
