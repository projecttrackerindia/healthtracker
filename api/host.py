"""Host mode: medical shops and labs take orders the way a driver takes rides.

A partner goes online, and every new order near them rings on the counter screen and on their phones for a short
window (45 seconds for a medicine order, 60 for a home-collection booking). Accept, and it is theirs. Decline or let
it run out, and it rings at the next best partner straight away. Nobody rings while they are offline, paused, closed
or already full, so a family is never left waiting on a shop that has stepped out.

Who rings first is not only who is nearest. Distance counts most, then how quickly and how often a partner answers
over the last two weeks, then what families thought of them. A shop that answers in ten seconds a kilometre further
away is a better bet than one next door that misses half its rings.

Partners that have never opened host mode keep the old behaviour (they are treated as available), so turning this
on changes nothing for anyone until they choose it.

    placed ──ring 45/60 s──▶ accepted ("checking" / "confirmed")
       │ decline / no answer
       └──▶ next best partner (up to dispatch.MAX_STORES) ──▶ Urban Health desk ("unclaimed")
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .admin import me as admin_me
from .db import get_db
from .models import HostOffer, LabTest, Order, PartnerUser, PushSub, Store, StoreItem, now
from .partner import me, my_store

IST = ZoneInfo("Asia/Kolkata")
FRESH_S = 90                   # a heartbeat newer than this means a screen is open at the counter
CLOSED = ("delivered", "ready", "cancelled", "refunded", "returned")
WORKING = {"medicine": ("checking", "packing", "out"), "lab": ("confirmed", "assigned", "en_route", "arrived")}
DEFAULTS = {"online": False, "since": 0, "pausedUntil": 0, "autoAccept": 0, "ringAll": True, "radiusKm": 5, "busyAt": 6,
            "hours": {"from": "08:00", "to": "22:30", "days": [0, 1, 2, 3, 4, 5, 6]}}
REASONS = {"busy": "Too busy right now", "no_stock": "Out of stock", "closing": "Closing soon", "far": "Too far", "no_tech": "No technician free"}


def window(kind: str) -> int:
    """Seconds a partner has to answer. Shorter for medicines: a family waiting for a fever syrup should not wait
    three minutes per shop."""
    try:
        return int(os.getenv("HOST_RING_LAB_S" if kind == "lab" else "HOST_RING_MED_S", "60" if kind == "lab" else "45"))
    except ValueError:
        return 60 if kind == "lab" else 45


def cfg(s: Store) -> dict:
    h = dict(DEFAULTS)
    h.update(s.host or {})
    h["hours"] = {**DEFAULTS["hours"], **((s.host or {}).get("hours") or {})}
    return h


def _mins(hhmm: str) -> int:
    try:
        a, b = hhmm.split(":")
        return int(a) * 60 + int(b)
    except Exception:
        return 0


def in_hours(s: Store, t: int | None = None) -> bool:
    if s.open_24h:
        return True
    h = cfg(s)["hours"]
    d = datetime.fromtimestamp(t or now(), IST)
    if d.weekday() not in (h.get("days") or []):
        return False
    m, a, b = d.hour * 60 + d.minute, _mins(h["from"]), _mins(h["to"])
    return a <= m < b if a <= b else (m >= a or m < b)     # a shop open past midnight


def next_open(s: Store, t: int | None = None) -> int:
    """The next moment the shop opens by its own hours, for "Close today"."""
    t = t or now()
    h = cfg(s)["hours"]
    d = datetime.fromtimestamp(t, IST)
    for add in range(1, 8):
        day = (d + timedelta(days=add)).replace(hour=0, minute=0, second=0, microsecond=0)
        if day.weekday() in (h.get("days") or list(range(7))):
            return int((day + timedelta(minutes=_mins(h["from"]))).timestamp())
    return t + 86400


def working(db: Session, s: Store) -> int:
    kind = "lab" if s.kind == "lab" else "medicine"
    return db.scalar(select(func.count(Order.id)).where(Order.store_id == s.id, Order.status.in_(WORKING[kind]))) or 0


def state(db: Session, s: Store, t: int | None = None) -> str:
    """legacy · offline · paused · closed · busy · online. Only legacy and online ring."""
    if s.host is None:
        return "legacy"
    h, t = cfg(s), t or now()
    if not h["online"]:
        return "offline"
    if (h.get("pausedUntil") or 0) > t:
        return "paused"
    if not in_hours(s, t):
        return "closed"
    if working(db, s) >= max(1, int(h.get("busyAt") or 6)):
        return "busy"
    return "online"


def available(db: Session, s: Store) -> bool:
    return state(db, s) in ("legacy", "online")


def stats(db: Session, ids: list[str], days: int = 14) -> dict[str, dict]:
    """Per partner: rings, answered, accepted, missed and the average answer time, over the last two weeks."""
    if not ids:
        return {}
    since = now() - days * 86400
    out = {i: {"rings": 0, "accepted": 0, "missed": 0, "declined": 0, "answer": 0.0, "n": 0} for i in ids}
    for o in db.scalars(select(HostOffer).where(HostOffer.store_id.in_(ids), HostOffer.offered_at >= since)).all():
        d = out[o.store_id]
        d["rings"] += 1
        if o.outcome in ("accepted", "auto"):
            d["accepted"] += 1
        elif o.outcome == "missed":
            d["missed"] += 1
        elif o.outcome == "declined":
            d["declined"] += 1
        if o.answered_at and o.outcome in ("accepted", "declined"):
            d["answer"] += o.answered_at - o.offered_at
            d["n"] += 1
    for d in out.values():
        d["avgAnswer"] = round(d["answer"] / d["n"]) if d["n"] else None
        d["acceptRate"] = round(100 * d["accepted"] / d["rings"]) if d["rings"] else None
    return out


def score(km: float, st: dict, s: Store) -> float:
    """Lower rings first. Distance dominates; slow or missed answers and poor ratings push a partner back."""
    v = km
    if st.get("rings", 0) >= 3:
        v += 2.5 * st["missed"] / st["rings"]
        v += 1.0 * st["declined"] / st["rings"]
    if st.get("avgAnswer") is not None:
        v += min(1.5, st["avgAnswer"] / 30)
    if (s.rating_n or 0) >= 5:
        v -= max(-0.5, min(0.5, (s.rating - 4) * 0.5))
    return v


def _dist(s: Store, lat, lng) -> float:
    from .booking import km
    if lat is None or s.lat is None:
        return 99.0
    return round(km((lat, lng), (s.lat, s.lng)), 1)


def candidates(db: Session, o: Order, skip: set[str]) -> list[tuple[float, Store]]:
    """Partners who can take this order now, best first."""
    from .booking import booked, cap, live, serves
    a = o.addr or {}
    lat, lng, pin = a.get("lat"), a.get("lng"), a.get("pin", "")
    out: list[tuple[float, Store]] = []
    if o.kind == "lab":
        codes = {i.get("code") for i in (o.items or []) if i.get("code")}
        for s in live(db, "lab"):
            if s.id in skip or (o.slot and not s.home_collection):
                continue
            have = {t.code for t in db.scalars(select(LabTest).where(LabTest.store_id == s.id, LabTest.code.in_(codes))).all()}
            if have != codes:
                continue
            d = _dist(s, lat, lng)
            limit = cfg(s)["radiusKm"] if s.host is not None else 12
            if not (serves(s, pin, lat, lng) and d <= max(limit, 1)):
                continue
            if o.slot and booked(db, s, o.slot) >= cap(s):
                continue
            if available(db, s):
                out.append((d, s))
    else:
        for s in live(db, "pharmacy"):
            if s.id in skip or not s.delivery:
                continue
            d = _dist(s, lat, lng)
            limit = cfg(s)["radiusKm"] if s.host is not None else 6
            if not (d <= limit or (s.host is None and serves(s, pin, lat, lng))):
                continue
            if available(db, s):
                out.append((d, s))
    st = stats(db, [s.id for _, s in out])
    return sorted(out, key=lambda x: score(x[0], st.get(x[1].id, {}), x[1]))


def current(db: Session, o: Order) -> HostOffer | None:
    return db.scalar(select(HostOffer).where(HostOffer.order_id == o.id, HostOffer.store_id == o.store_id, HostOffer.outcome == "ringing")
                     .order_by(HostOffer.id.desc()))


def close(db: Session, o: Order, outcome: str, reason: str = "") -> None:
    ho = current(db, o)
    if ho:
        ho.outcome, ho.reason = outcome, reason[:40]
        if outcome in ("accepted", "declined", "auto"):
            ho.answered_at = now()


def push_store(db: Session, sid: str, data: dict) -> int:
    """Ring every phone and counter browser this partner has switched notifications on for."""
    from . import push as PUSH
    if not PUSH.ready():
        return 0
    n = 0
    for p in db.scalars(select(PushSub).where(PushSub.household_id == f"store:{sid}")).all():
        ok, code, _ = PUSH.send(p.sub, data, ttl=window("lab"))
        if ok:
            n += 1
        elif code in (404, 410):
            db.delete(p)
        else:
            p.failures = (p.failures or 0) + 1
    return n


def _auto_ok(db: Session, o: Order, s: Store) -> bool:
    lim = int(cfg(s).get("autoAccept") or 0)
    if s.host is None or lim <= 0 or o.total > lim:
        return False
    if o.kind == "lab":
        return True
    from .models import CatalogMed
    skus = [i.get("sku") for i in (o.items or [])]
    if db.scalar(select(func.count(CatalogMed.sku)).where(CatalogMed.sku.in_(skus), CatalogMed.schedule == "H1")):
        return False                       # Schedule H1 always rings for a person
    stock = {i.sku: i.stock for i in db.scalars(select(StoreItem).where(StoreItem.store_id == s.id, StoreItem.sku.in_(skus))).all()}
    return all(stock.get(i.get("sku"), 0) >= int(i.get("qty", 1)) for i in (o.items or []))


def ring(db: Session, o: Order, s: Store, d: float = 0) -> None:
    """Offer the order to this partner now."""
    o.store_id, o.offered_at = s.id, now()
    o.store = s
    db.add(HostOffer(order_id=o.id, store_id=s.id, kind="lab" if o.kind == "lab" else "medicine", window=window(o.kind), km=d))
    db.flush()
    if _auto_ok(db, o, s):
        accept(db, o, s, None, auto=True)
        return
    if s.host is None or cfg(s).get("ringAll", True):
        what = ", ".join(i.get("name", "") for i in (o.items or [])[:2])
        try:
            push_store(db, s.id, {"title": f"New {'booking' if o.kind == 'lab' else 'order'} · ₹{o.total:,}", "body": f"{what} · answer in {window(o.kind)} s",
                                  "url": "/partner#host", "tag": f"offer-{o.id}", "ring": 1, "order": o.id})
        except Exception as e:                # a broken push service must never stop an order
            print("[host] push failed:", str(e)[:120], flush=True)


def accept(db: Session, o: Order, s: Store, u: PartnerUser | None, auto: bool = False) -> None:
    from .dispatch import family_line
    from .inbox import notify
    lab = o.kind == "lab"
    st = "confirmed" if lab else "checking"
    o.status, o.accepted_at = st, now()
    who = "Auto-accepted" if auto else (u.email if u else "")
    o.timeline = (o.timeline or []) + [{"s": st, "t": now(), "by": who, "note": "Accepted in host mode" + (" (auto)" if auto else "")}]
    close(db, o, "auto" if auto else "accepted")
    if lab:
        title, body = f"{s.name} confirmed your booking", (f"Home collection {o.slot}." if o.slot else "See you at the lab.")
    else:
        title, body = family_line(o, s) or (f"{s.name} accepted your order", "")
    notify(db, o.household_id, "order", title, body, {"order": o.id, "status": st, "kind": o.kind, "store": s.name}, o.member_id or "", "/app")


def move_on(db: Session, o: Order) -> bool:
    """The current partner declined or ran out of time: ring the next one, or hand it to the desk."""
    from .inbox import notify
    tl = o.timeline or []
    tried = list(o.tried or []) + ([o.store_id] if o.store_id not in (o.tried or []) else [])
    from . import dispatch
    nxt = candidates(db, o, set(tried)) if len(tried) < dispatch.MAX_STORES else []
    if nxt:
        d, s = nxt[0]
        o.tried = tried
        o.timeline = tl + [{"s": "reoffered", "t": now(), "to": s.id}]
        ring(db, o, s, d)
        if o.kind == "lab" and o.status == "placed":
            notify(db, o.household_id, "order", "Finding the quickest lab for you", f"{s.name} is being asked now. You never pay more than you booked.",
                   {"order": o.id, "status": "placed", "kind": "lab"}, o.member_id or "", "/app")
        return True
    o.tried = tried
    o.timeline = tl + [{"s": "unclaimed", "t": now()}]
    notify(db, o.household_id, "order", "Finding a partner for you",
           "Nearby partners are busy. Our team is calling them now — usually a few minutes.",
           {"order": o.id, "status": "placed", "kind": o.kind}, o.member_id or "", "/app")
    return False


def first_ring(db: Session, o: Order, s: Store) -> None:
    """A new order: ring the partner the family chose if they are taking orders, otherwise the best one nearby."""
    if o.kind not in ("medicine", "lab"):
        return
    if available(db, s):
        ring(db, o, s, _dist(s, (o.addr or {}).get("lat"), (o.addr or {}).get("lng")))
        return
    close_note = {"offline": "offline", "paused": "paused", "closed": "closed", "busy": "busy"}.get(state(db, s), "")
    db.add(HostOffer(order_id=o.id, store_id=s.id, kind=o.kind, window=0, outcome="closed", reason=close_note))
    o.offered_at = now()
    move_on(db, o)


def tick(db: Session) -> int:
    """Every few seconds: any ring that has run out moves to the next partner."""
    moved = 0
    t = now()
    db.flush()      # the re-read below replaces in-memory values with the database's, so write the caller's first
    due = [x.id for x in db.scalars(select(Order).where(Order.kind.in_(("medicine", "lab")), Order.status == "placed", Order.accepted_at.is_(None))).all()]
    for oid in due:
        # Read the order again under a row lock: a partner may have accepted it since the list above was read. The
        # accept path takes the same lock, so either the accept lands first (and this skips it) or this moves it on
        # first (and the accept is told the order went to another partner). Never both.
        o = db.get(Order, oid, with_for_update=True, populate_existing=True)
        try:
            if not o or o.status != "placed" or o.accepted_at:
                continue
            if any(x.get("s") == "unclaimed" for x in (o.timeline or [])):
                continue
            since = o.offered_at if o.offered_at is not None else (o.created or t)
            if t - since < window(o.kind):
                continue
            close(db, o, "missed" if since else "declined")
            move_on(db, o)
            moved += 1
        finally:
            db.commit()                  # one order at a time: the lock is never held while the next one is looked at
    return moved


def left(o: Order) -> int:
    if o.status != "placed" or any(x.get("s") == "unclaimed" for x in (o.timeline or [])):
        return 0
    return max(0, window(o.kind) - (now() - (o.offered_at or o.created or now())))


# ---- what the partner screen shows ---------------------------------------------------------------------------------
def _day0(t: int | None = None) -> int:
    d = datetime.fromtimestamp(t or now(), IST)
    return int(d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


def payout_date(t: int | None = None) -> str:
    """Two working days after today (Saturday and Sunday are not working days for banks' NEFT batches we use)."""
    d = datetime.fromtimestamp(t or now(), IST).date()
    n = 0
    while n < 2:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return d.isoformat()


def next_payout(db: Session, s: Store) -> dict:
    """Money we hold for this partner (paid online, order completed, not yet paid out), less our fee."""
    try:
        from .payouts import pending_for
        return pending_for(db, s)
    except ImportError:
        pass
    from .network import fee_for
    pct = fee_for(s)
    rows = db.scalars(select(Order).where(Order.store_id == s.id, Order.payment != "cod", Order.status.in_(("delivered", "ready")),
                                          Order.created >= now() - 14 * 86400)).all()
    gross = sum(o.total for o in rows)
    return {"amount": gross - round(gross * pct / 100), "date": payout_date(), "orders": len(rows), "bank": ((s.profile or {}).get("bank") or {}).get("last4", "")}


def demand(db: Session, s: Store) -> dict:
    """Where orders came from around this partner in the last two weeks, as coarse cells; and the busiest hours.
    Nothing about any patient: only counts per cell of roughly a kilometre."""
    from .booking import km
    kind = "lab" if s.kind == "lab" else "medicine"
    r = float(cfg(s)["radiusKm"] or 5)
    span = r * 1.4
    cells: dict[tuple[int, int], int] = {}
    hours = [0] * 24
    if s.lat is None:
        return {"cells": [], "peak": "", "radiusKm": r}
    since = now() - 14 * 86400
    for o in db.scalars(select(Order).where(Order.kind == kind, Order.created >= since).limit(4000)).all():
        a = o.addr or {}
        if a.get("lat") is None:
            continue
        dx = km((s.lat, s.lng), (s.lat, a["lng"])) * (1 if a["lng"] >= s.lng else -1)
        dy = km((s.lat, s.lng), (a["lat"], s.lng)) * (1 if a["lat"] >= s.lat else -1)
        if abs(dx) > span or abs(dy) > span:
            continue
        c = (int((dx / span + 1) * 4), int((1 - dy / span) * 3))
        cells[c] = cells.get(c, 0) + 1
        hours[datetime.fromtimestamp(o.created, IST).hour] += 1
    top = max(cells.values()) if cells else 1
    peak = ""
    if sum(hours) >= 6:
        best = max(range(24), key=lambda h: hours[h] + hours[(h + 1) % 24] + hours[(h + 2) % 24])
        f = lambda h: f"{(h % 12) or 12}{'AM' if h < 12 else 'PM'}"   # noqa: E731
        peak = f"Busy {f(best).rstrip('AMP')}–{f((best + 3) % 24)}"
    return {"cells": [{"x": (cx + .5) / 8, "y": (cy + .5) / 6, "w": round(n / top, 2)} for (cx, cy), n in cells.items() if n >= 2 or len(cells) <= 6],
            "peak": peak, "radiusKm": r}


def offer_json(db: Session, o: Order, s: Store) -> dict:
    from .network import fee_for
    from .partner import porder
    j = porder(db, o)
    pct = fee_for(s)
    a = o.addr or {}
    j.update({"left": left(o), "window": window(o.kind), "km": _dist(s, a.get("lat"), a.get("lng")), "area": a.get("area", ""),
              "feePct": pct, "receive": o.total - round(o.total * pct / 100)})
    if o.kind == "lab":
        free = db.scalar(select(PartnerUser).where(PartnerUser.store_id == s.id, PartnerUser.role == "tech", PartnerUser.active == True,  # noqa: E712
                                                   PartnerUser.id.notin_(select(Order.agent_id).where(Order.store_id == s.id, Order.status.in_(("assigned", "en_route", "arrived")),
                                                                                                   Order.agent_id.is_not(None)))))
        j["freeTech"] = (free.name or free.email.split("@")[0]) if free else ""
    return j


def page(db: Session, s: Store, u: PartnerUser) -> dict:
    h, t = cfg(s), now()
    kind = "lab" if s.kind == "lab" else "medicine"
    st = stats(db, [s.id]).get(s.id, {})
    d0 = _day0(t)
    today = db.scalars(select(HostOffer).where(HostOffer.store_id == s.id, HostOffer.offered_at >= d0)).all()
    ans = [x.answered_at - x.offered_at for x in today if x.answered_at and x.outcome in ("accepted", "declined")]
    ringing = [o for o in db.scalars(select(Order).where(Order.store_id == s.id, Order.status == "placed", Order.kind == kind)).all() if left(o) > 0]
    tod = db.scalars(select(Order).where(Order.store_id == s.id, Order.kind == kind, Order.created >= d0, Order.accepted_at.is_not(None))
                     .order_by(Order.created.desc()).limit(40)).all()
    week = []
    for i in range(6, -1, -1):
        a = _day0(t - i * 86400)
        rows = db.execute(select(func.count(Order.id), func.coalesce(func.sum(Order.total), 0)).where(
            Order.store_id == s.id, Order.created >= a, Order.created < a + 86400, Order.status.notin_(("cancelled", "placed")))).one()
        week.append({"day": datetime.fromtimestamp(a, IST).strftime("%a"), "orders": rows[0], "amount": int(rows[1]), "today": i == 0})
    devs = db.scalar(select(func.count(PushSub.id)).where(PushSub.household_id == f"store:{s.id}")) or 0
    from .partner import LABEL
    return {
        "state": state(db, s, t), "settings": {k: h[k] for k in ("online", "since", "pausedUntil", "autoAccept", "ringAll", "radiusKm", "busyAt", "hours")},
        "open24": bool(s.open_24h), "inHours": in_hours(s, t), "kind": kind, "window": window(kind),
        "working": working(db, s), "devices": devs + (1 if t - (s.seen_at or 0) < FRESH_S else 0), "pushDevices": devs,
        "answerToday": round(sum(ans) / len(ans)) if ans else None, "missedToday": sum(1 for x in today if x.outcome == "missed"),
        "acceptRate": st.get("acceptRate"), "avgAnswer": st.get("avgAnswer"),
        "offers": [offer_json(db, o, s) for o in ringing],
        "today": {"orders": len(tod), "done": sum(1 for o in tod if o.status in CLOSED and o.status != "cancelled"),
                  "amount": sum(o.total for o in tod if o.status != "cancelled"),
                  "rows": [{"id": o.id, "member": (o.member or "Patient").split(" ")[0] + (" " + o.member.split(" ")[1][0] + "." if len((o.member or "").split(" ")) > 1 else ""),
                            "items": len(o.items or []), "status": o.status, "label": LABEL.get(o.status, o.status), "slot": o.slot, "total": o.total,
                            "courier": o.courier or "", "at": o.accepted_at} for o in tod]},
        "week": week, "payout": next_payout(db, s), "demand": demand(db, s),
        "canEdit": u.role in ("owner", "manager"), "reasons": REASONS,
    }


# ---- API -------------------------------------------------------------------------------------------------------------
r = APIRouter(prefix="/api/partner/host")


def _partner(u: PartnerUser = Depends(me), db: Session = Depends(get_db, scope="function")) -> tuple[PartnerUser, Store]:
    s = my_store(db, u)
    if s.kind not in ("pharmacy", "lab"):
        raise HTTPException(404, "Host mode is for medical shops and labs.")
    if u.role in ("tech", "delivery"):
        raise HTTPException(403, "Ask the shop or lab to go online.")
    return u, s


@r.get("")
def get_page(ctx=Depends(_partner), db: Session = Depends(get_db, scope="function")):
    u, s = ctx
    tick(db)
    return page(db, s, u)


@r.post("/beat")
def beat(ctx=Depends(_partner), db: Session = Depends(get_db, scope="function")):
    """The counter screen is open. Also answers with what is ringing, so it is the screen's only poll."""
    u, s = ctx
    s.seen_at = now()
    tick(db)
    kind = "lab" if s.kind == "lab" else "medicine"
    ringing = [o for o in db.scalars(select(Order).where(Order.store_id == s.id, Order.status == "placed", Order.kind == kind)).all() if left(o) > 0]
    return {"state": state(db, s), "offers": [offer_json(db, o, s) for o in ringing], "working": working(db, s)}


class OnlineIn(BaseModel):
    online: bool


@r.put("/online")
def set_online(b: OnlineIn, ctx=Depends(_partner), db: Session = Depends(get_db, scope="function")):
    u, s = ctx
    if not s.verified:
        raise HTTPException(409, "Your shop is still being verified. You can go online once Urban Health approves it.")
    h = cfg(s)
    if b.online and not h["online"]:
        h["since"] = now()
    h["online"], h["pausedUntil"] = b.online, 0
    s.host, s.seen_at = h, now()
    from .activity import act
    act(db, u, "host", "Went online" if b.online else "Went offline", s.id, 0)
    return page(db, s, u)


class PauseIn(BaseModel):
    minutes: int = Field(0, ge=0, le=720)
    today: bool = False


@r.post("/pause")
def pause(b: PauseIn, ctx=Depends(_partner), db: Session = Depends(get_db, scope="function")):
    u, s = ctx
    h = cfg(s)
    h["online"] = True
    h["since"] = h.get("since") or now()
    h["pausedUntil"] = next_open(s) if b.today else (now() + b.minutes * 60 if b.minutes else 0)
    s.host = h
    from .activity import act
    act(db, u, "host", "Closed for today" if b.today else (f"Paused {b.minutes} min" if b.minutes else "Resumed"), s.id, 0)
    return page(db, s, u)


class HoursIn(BaseModel):
    model_config = {"populate_by_name": True}
    from_: str = Field("08:00", alias="from", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    to: str = Field("22:30", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    days: list[int] = [0, 1, 2, 3, 4, 5, 6]


class SettingsIn(BaseModel):
    autoAccept: int = Field(0, ge=0, le=20000)
    ringAll: bool = True
    radiusKm: float = Field(5, ge=1, le=15)
    busyAt: int = Field(6, ge=1, le=40)
    hours: HoursIn | None = None


@r.put("/settings")
def settings(b: SettingsIn, ctx=Depends(_partner), db: Session = Depends(get_db, scope="function")):
    u, s = ctx
    if u.role not in ("owner", "manager"):
        raise HTTPException(403, "Only the owner or a manager can change host settings.")
    h = cfg(s)
    h.update({"autoAccept": b.autoAccept, "ringAll": b.ringAll, "radiusKm": b.radiusKm, "busyAt": b.busyAt})
    if b.hours:
        days = sorted({d for d in b.hours.days if 0 <= d <= 6})
        if not days:
            raise HTTPException(400, "Choose at least one day you are open.")
        if b.hours.from_ == b.hours.to:
            raise HTTPException(400, "Opening and closing time can't be the same.")
        h["hours"] = {"from": b.hours.from_, "to": b.hours.to, "days": days}
    s.host = h
    from .activity import act
    act(db, u, "host", "Changed host settings", s.id, 0)
    return page(db, s, u)


def _offer(db: Session, s: Store, oid: str) -> Order:
    o = db.get(Order, oid, with_for_update=True, populate_existing=True)
    if not o or o.store_id != s.id:
        raise HTTPException(404, "This order went to another partner.")
    if o.status != "placed" or o.accepted_at:
        raise HTTPException(409, "This order has already been answered.")
    if any(x.get("s") == "unclaimed" for x in (o.timeline or [])):
        raise HTTPException(409, "Time ran out and Urban Health has this order now.")
    return o


@r.post("/offers/{oid}/accept")
def accept_offer(oid: str, ctx=Depends(_partner), db: Session = Depends(get_db, scope="function")):
    u, s = ctx
    o = _offer(db, s, oid)
    accept(db, o, s, u)
    from .activity import act
    act(db, u, "order", f"Accepted {o.id} in host mode", o.id, o.total)
    return {"ok": True, "status": o.status}


class DeclineIn(BaseModel):
    reason: str = "busy"


@r.post("/offers/{oid}/decline")
def decline_offer(oid: str, b: DeclineIn, ctx=Depends(_partner), db: Session = Depends(get_db, scope="function")):
    u, s = ctx
    o = _offer(db, s, oid)
    reason = b.reason if b.reason in REASONS else "busy"
    close(db, o, "declined", reason)
    o.timeline = (o.timeline or []) + [{"s": "passed", "t": now(), "by": u.email, "note": reason}]
    move_on(db, o)
    return {"ok": True}


class SubIn(BaseModel):
    subscription: dict


@r.get("/push-key")
def push_key(ctx=Depends(_partner)):
    from . import push as PUSH
    return {"key": PUSH.public_key() if PUSH.ready() else ""}


@r.post("/push")
def push_on(b: SubIn, ctx=Depends(_partner), db: Session = Depends(get_db, scope="function")):
    from . import push as PUSH
    u, s = ctx
    if not PUSH.ready():
        raise HTTPException(503, "Phone notifications are not set up on this server yet.")
    sub = b.subscription
    if not isinstance(sub, dict) or not str(sub.get("endpoint", "")).startswith("https://") or not isinstance(sub.get("keys"), dict):
        raise HTTPException(400, "bad subscription")
    row = db.scalar(select(PushSub).where(PushSub.endpoint == sub["endpoint"]))
    if row:
        row.user_id, row.household_id, row.sub, row.failures = u.id, f"store:{s.id}", sub, 0
    else:
        db.add(PushSub(user_id=u.id, household_id=f"store:{s.id}", endpoint=sub["endpoint"], sub=sub, ua="partner"))
    return {"ok": True}


@r.post("/push/test")
def push_test(ctx=Depends(_partner), db: Session = Depends(get_db, scope="function")):
    u, s = ctx
    n = push_store(db, s.id, {"title": "Host mode test", "body": "This is how a new order will ring on this device.", "url": "/partner#host", "tag": "host-test", "ring": 1})
    return {"sent": n}


# ---- the Urban Health desk: who is online right now --------------------------------------------------------------------
ra = APIRouter(prefix="/api/admin/host")


@ra.get("")
def live_partners(a=Depends(admin_me), db: Session = Depends(get_db, scope="function")):
    rows = db.scalars(select(Store).where(Store.kind.in_(("pharmacy", "lab")), Store.active == True, Store.verified == True)).all()  # noqa: E712
    st = stats(db, [s.id for s in rows], 7)
    t = now()
    out = []
    for s in rows:
        x = st.get(s.id, {})
        out.append({"id": s.id, "name": s.name, "kind": s.kind, "area": s.area, "city": s.city, "lat": s.lat, "lng": s.lng,
                    "state": state(db, s, t), "seen": s.seen_at or 0, "screen": t - (s.seen_at or 0) < FRESH_S, "working": working(db, s),
                    "rings": x.get("rings", 0), "acceptRate": x.get("acceptRate"), "avgAnswer": x.get("avgAnswer"), "missed": x.get("missed", 0)})
    counts = {k: sum(1 for o in out if o["state"] == k) for k in ("online", "busy", "paused", "closed", "offline", "legacy")}
    ringing = db.scalar(select(func.count(HostOffer.id)).where(HostOffer.outcome == "ringing")) or 0
    return {"partners": sorted(out, key=lambda o: (o["state"] != "online", o["name"])), "counts": counts, "ringing": ringing}
