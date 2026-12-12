"""Public API (/api/v1). The app sends its anonymous household key in X-DoKKo-Key; no login yet."""
from __future__ import annotations

import json
import re
import math
import os
import time
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from . import ai as AI
CATALOG_RX = {x["id"]: bool(x.get("rx")) for x in AI.CATALOG}
from .db import get_db
from .models import AiCache, AiJob, Household, User, LabTest, Order, PartnerUser, Plan, Seasonal, Store, StoreItem, Subscription, Video, now
from .launch import fair_use, free_now, plan_of, state as launch_state
from .security import valid_key
from .seed import CITIES, TESTS

r = APIRouter(prefix="/api/v1")
MAX_UPLOAD = 15 * 1024 * 1024
AI_CAP = {"free": 3, "family": 30, "plus": 100000}


# ---------------------------------------------------------------------------------------------------------------------
def km(lat1, lng1, lat2, lng2):
    p = math.pi / 180
    a = .5 - math.cos((lat2 - lat1) * p) / 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * (1 - math.cos((lng2 - lng1) * p)) / 2
    return 12742 * math.asin(math.sqrt(a))


def nearest_city(lat, lng):
    best, bd = None, 1e9
    for city, c in CITIES.items():
        for _, la, lo in c["areas"]:
            d = km(lat, lng, la, lo)
            if d < bd:
                best, bd = city, d
    return best, bd


def household(db: Session, key: str | None, create=True) -> Household | None:
    k = valid_key(key)
    if not k:
        return None
    h = db.scalar(select(Household).where(Household.key == k))
    if h is None and create:
        # the app's first two requests can race to create the same household: let the loser pick up the winner's row
        from sqlalchemy.exc import IntegrityError
        try:
            with db.begin_nested():
                h = Household(key=k)
                db.add(h)
                db.flush()
        except IntegrityError:
            h = db.scalar(select(Household).where(Household.key == k))
    if h:
        h.last_seen = now()
        if h.blocked:
            raise HTTPException(403, "This install has been blocked. Contact support.")
    return h


def store_json(s: Store, d=None, extra=None):
    o = {"id": s.id, "kind": s.kind, "name": s.name, "brand": s.brand, "area": s.area, "city": s.city, "address": s.address, "phone": s.phone,
         "hours": s.hours, "open24": s.open_24h, "rating": (s.rating if s.rating_n else 0), "ratingN": s.rating_n, "discount": s.discount_pct, "delivery": s.delivery,
         "fee": s.delivery_fee, "freeAbove": s.free_above, "etaMin": s.eta_min, "home": s.home_collection, "collectionFee": s.collection_fee,
         "verified": s.verified, "licence": s.licence, "lat": s.lat, "lng": s.lng}
    if d is not None:
        o["km"] = round(d, 1)
    if extra:
        o.update(extra)
    return o


class Loc(BaseModel):
    lat: float | None = None
    lng: float | None = None
    city: str | None = None


def resolve_loc(db: Session, loc: Loc, h: Household | None):
    lat, lng = loc.lat, loc.lng
    if (lat is None or lng is None) and h and h.lat is not None:
        lat, lng = h.lat, h.lng
    if lat is None or lng is None:
        city = loc.city or (h.city if h else "") or "Hyderabad"
        c = CITIES.get(city) or CITIES["Hyderabad"]
        lat, lng = c["areas"][0][1], c["areas"][0][2]
        return lat, lng, city, True
    if h and (h.lat is None or km(lat, lng, h.lat, h.lng) > 2):
        h.lat, h.lng = lat, lng
        h.city = nearest_city(lat, lng)[0] or h.city
    return lat, lng, nearest_city(lat, lng)[0], False


# ---------------------------------------------------------------------------------------------------------------------
def _service_center(db: Session) -> dict | None:
    """Where the live partners are: the map starts there for someone with no saved place, instead of a fixed city."""
    rows = db.execute(select(Store.lat, Store.lng).where(Store.active == True, Store.verified == True, Store.kind.in_(("pharmacy", "lab")))).all()  # noqa: E712
    if not rows:
        return None
    return {"lat": round(sum(r[0] for r in rows) / len(rows), 5), "lng": round(sum(r[1] for r in rows) / len(rows), 5)}


@r.get("/config")
def config(db: Session = Depends(get_db, scope="function")):
    return {"center": _service_center(db), "version": os.getenv("RAILWAY_GIT_COMMIT_SHA", "dev")[:8], "region": os.getenv("DOKKO_REGION", "IN"),
            "emergency": {"national": "112", "ambulance": "108"}, "languages": ["en", "hi", "te"],
            # public: only whether smart reading is available. The provider and model stay server-side (named in the privacy policy).
            "ai": {"engine": "ai" if AI.available() else "local"},
            "payments": "razorpay" if (os.getenv("RAZORPAY_KEY_ID") and os.getenv("RAZORPAY_KEY_SECRET")) else ("upi" if _upi_on() else "door"), "cities": list(CITIES),
            # the browser key is restricted to our referrers and to the Maps JavaScript API; mapId (optional) turns on
            # Advanced Markers and cloud styling. Geocoding, Places and Routes go through our server with the server key.
            "maps": {"provider": "google" if os.getenv("GOOGLE_MAPS_KEY") else "osm", "key": os.getenv("GOOGLE_MAPS_KEY", ""),
                     "mapId": (os.getenv("GOOGLE_MAPS_MAP_ID") or "").strip()[:64] if os.getenv("GOOGLE_MAPS_KEY") else ""},
            "launch": launch_state()}


class Hello(BaseModel):
    name: str = ""
    members: int = 1
    city: str = ""
    lat: float | None = None
    lng: float | None = None
    phone: str = ""
    email: str = ""


@r.post("/hello")
def hello(body: Hello, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    from .auth import current_user
    h = household(db, x_dokko_key)
    if not h:
        raise HTTPException(400, "missing household key")
    u = current_user(request, db)
    if u:  # signed in: this account's orders, plan and AI quota follow it to every device
        if u.household_id and u.household_id != h.id:
            own = db.get(Household, u.household_id)
            if own:
                return {"adoptKey": own.key}
        if not u.household_id:
            # the first sign-in that claims a family is its admin; people who join by invitation come in as members or caregivers
            others = db.scalar(select(User.id).where(User.household_id == h.id, User.id != u.id))
            u.role = u.role if others else "admin"
        u.household_id = h.id
    if body.name:
        h.name = body.name[:80]
    if body.members:
        h.members = max(1, min(30, body.members))
    if body.city:
        h.city = body.city[:80]
    if body.phone:
        h.phone = body.phone[:24]
    if body.email:
        h.email = body.email[:120]
    if body.lat is not None and body.lng is not None:
        h.lat, h.lng = body.lat, body.lng
        h.city = nearest_city(body.lat, body.lng)[0] or h.city
    used = db.scalar(select(func.count(AiJob.id)).where(AiJob.household_id == h.id, AiJob.t > now() - 30 * 86400)) or 0
    claimed = bool(u) or bool(db.scalar(select(User.id).where(User.household_id == h.id).limit(1)))
    return {"id": h.id, "account": ({"name": u.name, "email": u.email, "phone": u.phone} if u else None), "claimed": claimed, "plan": plan_of(h), "planUntil": None if free_now() else h.plan_until, "launch": launch_state(), "city": h.city, "ai": {"used": used, "cap": fair_use() if free_now() else AI_CAP.get(plan_of(h), 3), "today": docs_today(db, h), "dayCap": AI_DAY_DOCS}, "orders": db.scalar(select(func.count(Order.id)).where(Order.household_id == h.id)) or 0}


# ---- partners -------------------------------------------------------------------------------------------------------
NEAR_KM, DELIVER_KM = 50, 15   # how far a listed partner may be; how far a pharmacy delivers


@r.get("/stores")
def stores(kind: str = "pharmacy", lat: float | None = None, lng: float | None = None, city: str | None = None, q: str = "", limit: int = 12,
           db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key, create=False)
    la, lo, cty, approx = resolve_loc(db, Loc(lat=lat, lng=lng, city=city), h)
    rows = db.scalars(select(Store).where(Store.kind == kind, Store.active == True, Store.verified == True)).all()  # noqa: E712
    out = []
    lim = NEAR_KM * (2 if approx else 1)   # only partners that can actually serve this place
    for s in rows:
        d = km(la, lo, s.lat, s.lng)
        if q and q.lower() not in (s.name + s.area + s.city).lower():
            continue
        if d > lim:
            continue
        out.append((d, s))
    out.sort(key=lambda x: x[0])
    return {"city": cty, "approx": approx, "stores": [store_json(s, d) for d, s in out[:limit]]}


class QuoteItem(BaseModel):
    sku: str = ""
    name: str = ""
    qty: int = Field(1, ge=1, le=20)


class QuoteReq(Loc):
    items: list[QuoteItem]


@r.post("/quotes")
def quotes(body: QuoteReq, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    """Compare nearby pharmacies for a basket: price per store, discount, delivery fee, ETA, rating, 'ordered before'."""
    h = household(db, x_dokko_key, create=False)
    la, lo, cty, approx = resolve_loc(db, body, h)
    rows = db.scalars(select(Store).where(Store.kind == "pharmacy", Store.active == True, Store.verified == True)).all()  # noqa: E712
    lim = DELIVER_KM * (2 if approx else 1)   # a pharmacy far away cannot deliver in an hour, so it is not offered
    near = sorted(((d, s) for d, s in ((km(la, lo, s.lat, s.lng), s) for s in rows) if d <= lim), key=lambda x: x[0])[:10]
    if not near:
        return {"city": cty, "approx": approx, "stores": []}
    ids = [s.id for _, s in near]
    items = db.scalars(select(StoreItem).where(StoreItem.store_id.in_(ids))).all()
    by = {}
    for it in items:
        by.setdefault(it.store_id, {})[it.sku] = it
    prev = set()
    if h:
        prev = {o.store_id for o in db.scalars(select(Order).where(Order.household_id == h.id)).all()}
    want = [(i.sku or AI.match_sku(i.name or "") and AI.match_sku(i.name)["id"] or "", i.name, i.qty) for i in body.items]
    res = []
    for d, s in near:
        inv = by.get(s.id, {})
        lines, sub, mrp, missing = [], 0, 0, []
        for sku, name, qty in want:
            it = inv.get(sku)
            if it and it.stock > 0:
                lines.append({"sku": sku, "name": it.name, "qty": qty, "price": it.price, "mrp": it.mrp})
                sub += it.price * qty
                mrp += it.mrp * qty
            else:
                missing.append(name or sku)
        fee = 0 if (s.free_above and sub >= s.free_above) or not s.delivery else s.delivery_fee
        res.append({**store_json(s, d), "lines": lines, "missing": missing, "subtotal": sub, "mrpTotal": mrp, "saving": mrp - sub, "fee": fee,
                    "total": sub + fee, "complete": not missing, "orderedBefore": s.id in prev, "eta": _eta_text(s.eta_min)})
    comp = [x for x in res if x["complete"]] or res
    tags = {}
    # a badge only means something next to another choice, and only when it is true (rated by real orders, a real saving)
    for key, label, fn in (("total", "Cheapest", lambda x: x["total"]), ("km", "Nearest", lambda x: x["km"]), ("etaMin", "Fastest", lambda x: x["etaMin"]),
                           ("rating", "Best rated", lambda x: -x["rating"]), ("saving", "Biggest discount", lambda x: -x["saving"])):
        if len(comp) < 2:
            break
        best = min(comp, key=fn)
        if (key == "rating" and (best.get("ratingN") or 0) < 3) or (key == "saving" and not best["saving"]):
            continue
        tags.setdefault(best["id"], []).append(label)
    for x in res:
        x["tags"] = tags.get(x["id"], []) + (["Ordered before"] if x["orderedBefore"] else [])
        x["score"] = round(100 - x["total"] / max(1, min(c["total"] for c in comp)) * 30 - x["km"] * 2 - x["etaMin"] / 10 + x["rating"] * 4 + (6 if x["orderedBefore"] else 0) - (40 if not x["complete"] else 0), 1)
    res.sort(key=lambda x: -x["score"])
    return {"city": cty, "approx": approx, "stores": res, "recommended": res[0]["id"] if res else None}


def _eta_text(m):
    if m < 60:
        return f"{m} min"
    if m < 24 * 60:
        return f"{round(m / 60, 1):g} h"
    return f"{round(m / 1440)} day{'s' if m >= 2880 else ''}"


# ---- orders ---------------------------------------------------------------------------------------------------------
STEPS_MED = [("placed", "Order placed"), ("checking", "Pharmacist checking"), ("packing", "Packing"), ("out", "Out for delivery"), ("delivered", "Delivered")]
STEPS_SHOP = [("placed", "Order placed"), ("checking", "Confirmed"), ("packing", "Packed"), ("out", "Shipped"), ("delivered", "Delivered")]
# "confirmed" used to be labelled "Phlebotomist assigned", which was a promise the product could not keep: no
# person was attached to the booking. The assignment is now a state of its own, with a named technician.
STEPS_LAB = [("placed", "Booked"), ("confirmed", "Lab confirmed"), ("assigned", "Technician assigned"),
             ("en_route", "On the way"), ("arrived", "At your door"), ("collected", "Sample collected"),
             ("processing", "In the lab"), ("ready", "Report ready")]
DEMO_SECONDS = [0, 20, 40, 70, 95, 120, 180, 300]  # demo clock: how the status advances when no partner app is connected


class OrderReq(BaseModel):
    store: str
    kind: str = "medicine"
    items: list[dict]
    address: str = ""
    member: str = ""
    rxShared: bool = False
    rxDocs: list[str] = []
    memberId: str = ""
    slot: str = ""
    payment: str = "cod"
    lat: float | None = None
    lng: float | None = None
    addr: dict | None = None   # a saved address from the profile (home / work / other)


ADDR_KEYS = ("label", "name", "phone", "line1", "line2", "landmark", "area", "city", "state", "pin", "note")


def clean_addr(a: dict | None) -> dict | None:
    if not isinstance(a, dict):
        return None
    out = {k: str(a.get(k, "")).strip()[:120] for k in ADDR_KEYS if a.get(k)}
    for k in ("lat", "lng"):
        try:
            if a.get(k) is not None:
                out[k] = round(float(a[k]), 6)
        except (TypeError, ValueError):
            pass
    return out or None


def addr_line(a: dict | None) -> str:
    if not a:
        return ""
    parts = [a.get("line1"), a.get("line2"), a.get("landmark"), a.get("area"), a.get("city")]
    s = ", ".join(x for x in parts if x)
    if a.get("pin"):
        s += f" - {a['pin']}"
    who = " · ".join(x for x in (a.get("name"), a.get("phone")) if x)
    return (who + " · " if who else "") + s


def _status(o: Order):
    steps = STEPS_LAB if o.kind == "lab" else STEPS_SHOP if o.kind == "shop" else STEPS_MED
    if o.status == "cancelled":
        return steps, -1
    # Two sources, and the family sees whichever is further along. The timeline is the richer record, but it
    # is written alongside the status rather than by it — so an order whose status moved without a timeline
    # entry (an admin fixing something, a migration, a partner integration) would otherwise show the family a
    # step that is behind reality.
    seen = max(i for i, (k, _) in enumerate(steps) if any(t["s"] == k for t in (o.timeline or [])) or i == 0)
    now_at = next((i for i, (k, _) in enumerate(steps) if k == o.status), -1)
    live = max(seen, now_at)
    i = live
    if os.getenv("APP_ENV", "production") != "production" and os.getenv("DEMO_PROGRESS", "1") != "0":
        # demo progression on staging only (DEMO_PROGRESS=0 turns it off for end-to-end runs): in production, only the partner (or admin) advances an order
        el = now() - o.created
        i = max(live, max(i for i, s in enumerate(DEMO_SECONDS) if el >= s))
        i = min(i, len(steps) - 1)  # DEMO_SECONDS is longer than the shop and medicine step lists
    if o.status in ("return_requested", "returned", "refunded"):
        return steps, i
    return steps, i


def _live(o):
    from .dispatch import live
    try:
        return live(o)
    except Exception:
        return None


def _bag_return(o: Order):
    """Hospital bag orders: whether a return can be asked for, and where the latest request stands (bagreturns.py)."""
    if o.kind != "shop":
        return None
    from .bagreturns import summary
    return summary(o)


def order_json(o: Order):
    steps, i = _status(o)
    return {"id": o.id, "kind": o.kind, "store": store_json(o.store) if o.store else None, "items": o.items, "subtotal": o.subtotal, "fee": o.fee,
            "discount": o.discount, "total": o.total, "address": o.address, "member": o.member, "memberId": o.member_id or "", "rxShared": o.rx_shared, "slot": o.slot,
            "status": "cancelled" if i < 0 else (o.status if o.status in ("return_requested", "returned", "refunded") else steps[i][0]), "step": i, "steps": [s[1] for s in steps], "created": o.created, "eta": o.eta,
            "payment": o.payment, "rating": o.rating, "ratingTags": o.rating_tags, "ratingNote": o.rating_note, "timeline": o.timeline, "addr": o.addr, "doorCode": o.door_code, "sampleId": o.sample_id, "cancelFee": o.cancel_fee, "live": _live(o),
            "visitRating": o.visit_rating, "visitTags": o.visit_tags, "ret": _bag_return(o),
            # Fasting tests: the family can tell the technician when they last ate, before the knock on the door
            "fastNeed": needs_fasting(o), "fastOk": next(({"t": x.get("t"), "since": x.get("since", "")} for x in reversed(o.timeline or []) if x.get("s") == "fasting_ok"), None),
            # Asked once the sample is in the bag and the person is still fresh in mind — not days later when
            # the report lands, by which time the family is rating the report and calling it the visit.
            "canRateVisit": bool(o.kind == "lab" and o.agent_id and o.done_at and o.visit_rating is None),
            # Who checked the prescription, shown to the family. A registration number is a public
            # professional credential, and showing it is most of what separates a pharmacy from a website
            # that posts medicines.
            "checkedBy": _checked_by(o)}


def _checked_by(o: Order) -> dict | None:
    """The pharmacist's own session, not a new one: order_json runs in a loop over a family's orders, and
    opening a connection per row is how a list of twelve becomes twelve round-trips to the database."""
    if o.kind != "medicine" or not o.verified_at:
        return None
    from sqlalchemy.orm import object_session

    from api.models import PartnerUser

    db = object_session(o)
    p = db.get(PartnerUser, o.verified_by) if (db and o.verified_by) else None
    return {"name": (p.name or "Our pharmacist") if p else "Our pharmacist",
            "regNo": (p.reg_no or "") if p else "", "at": o.verified_at}


# Narcotic and psychotropic (NDPS) and Schedule X medicines: never sold online, whatever the prescription says.
NOT_ONLINE = re.compile(r"(?i)\b(morphine|fentanyl|buprenorphine|pentazocine|pethidine|methadone|oxycodone|ketamine|codeine|methylphenidate|"
                        r"modafinil|secobarbital|amobarbital|glutethimide|meprobamate)\b")


@r.post("/orders")
def create_order(body: OrderReq, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key)
    if not h:
        raise HTTPException(400, "missing household key")
    from .auth import current_user
    from .people import order_allowed
    if not order_allowed(db, current_user(request, db), body.memberId, write=True):
        raise HTTPException(403, "Only they, or someone who looks after them, can book this.")
    s = db.get(Store, body.store)
    if not s or not s.active or not s.verified:   # a partner still in onboarding takes no orders
        raise HTTPException(404, "store not found")
    if body.kind == "lab":
        codes = [i.get("code") for i in body.items]
        tests = {t.code: t for t in db.scalars(select(LabTest).where(LabTest.store_id == s.id, LabTest.code.in_(codes))).all()}
        lines = [{"code": c, "name": tests[c].name, "price": tests[c].price, "fasting": tests[c].fasting} for c in codes if c in tests]
        sub = sum(l["price"] for l in lines)
        fee = s.collection_fee if body.slot else 0
        disc = 0
    else:
        inv = {i.sku: i for i in db.scalars(select(StoreItem).where(StoreItem.store_id == s.id)).all()}
        from .models import CatalogMed
        sched = {m.sku: (m.schedule or "") for m in db.scalars(select(CatalogMed).where(CatalogMed.sku.in_([str(i.get("sku")) for i in body.items]))).all()}
        lines, sub, disc = [], 0, 0
        for i in body.items:
            it = inv.get(i.get("sku"))
            if not it:
                continue
            if s.kind == "shop":
                from .models import ShopProduct
                sp = db.get(ShopProduct, it.sku)
                if sp and not sp.active:
                    continue   # off sale (the hospital bag is sold on /hospital-bag)
            if sched.get(it.sku) == "X" or NOT_ONLINE.search(it.name or ""):
                # Schedule X and NDPS medicines may not be sold or delivered online in India, prescription or not.
                raise HTTPException(400, f"{it.name} can't be ordered online by law. Buy it at a pharmacy counter with the original prescription.")
            q = max(1, min(20, int(i.get("qty", 1))))
            rx = bool(i.get("rx")) or bool(CATALOG_RX.get(it.sku))  # the catalogue decides, not the browser
            line = {"sku": it.sku, "name": it.name, "qty": q, "price": it.price, "mrp": it.mrp, "rx": rx, "member": str(i.get("member", ""))[:40]}
            if i.get("size"):
                line["size"] = str(i.get("size"))[:12]
            lines.append(line)
            sub += it.price * q
            disc += (it.mrp - it.price) * q
            it.stock = max(0, it.stock - q)
        fee = 0 if (s.free_above and sub >= s.free_above) or not s.delivery else s.delivery_fee
    if not lines:
        raise HTTPException(400, "nothing available at this store")
    if body.kind != "lab" and any(l.get("rx") for l in lines) and not body.rxShared:
        raise HTTPException(400, "This order has prescription-only medicines. Upload or choose the prescription first; the pharmacist must see it before dispensing.")
    if body.kind != "lab" and s.kind == "pharmacy":
        from .desk import order_take
        order_take(db, s, lines)
    rx_files = [str(x)[:48] for x in body.rxDocs[:6]] if body.rxShared else []
    kind = "lab" if body.kind == "lab" else "shop" if s.kind == "shop" else "medicine"
    if body.payment not in ("cod", "upi", "online"):
        raise HTTPException(400, "payment must be cod, upi or online")
    if body.payment == "online" and not (os.getenv("RAZORPAY_KEY_ID") and os.getenv("RAZORPAY_KEY_SECRET")):
        raise HTTPException(400, "Online payment is not switched on yet. Choose pay at the door.")
    from . import booking
    _ca = booking.check_order(db, s, body, h.id)
    if _ca:
        body.addr = _ca
        body.address = ""
    o = Order(household_id=h.id, store_id=s.id, kind=kind, items=lines, subtotal=sub, fee=fee, discount=disc, total=sub + fee,
              address=(body.address or addr_line(clean_addr(body.addr)))[:240], addr=clean_addr(body.addr), member=body.member[:80], member_id=body.memberId[:32] or None, rx_files=rx_files, rx_shared=body.rxShared, slot=body.slot[:40], payment=body.payment[:24],
              timeline=[{"s": "placed", "t": now()}], eta=now() + s.eta_min * 60)
    db.add(o)
    db.flush()
    o.store = s
    if kind in ("medicine", "lab"):
        # Host mode: ring the partner the family chose if they are taking orders, otherwise the best one nearby.
        from .host import first_ring
        first_ring(db, o, s)
        s = o.store or s
    booking.after_order(db, o, s)
    try:
        from .partner import alert_store
        what = ", ".join(f"{l.get('name', '')}" + (f" ×{l.get('qty')}" if l.get("qty") else "") for l in lines[:5])
        alert_store(db, s.id, f"New {'lab booking' if body.kind == 'lab' else 'medicine order'} {o.id} · ₹{o.total}",
                    f"{body.member or 'A family'} placed {o.id}: {what}.\n{'Slot: ' + body.slot if body.slot else ''}\nAddress: {o.address or '—'}\nPayment: {o.payment}.")
    except Exception as e:
        print("[orders] store alert failed:", str(e)[:120], flush=True)
    return order_json(o)


@r.get("/orders/{oid}/track")
def order_track(oid: str, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    """Where the technician is, for this family's own booking and only while someone is actually travelling."""
    from api.tech import track_for_family

    from .auth import current_user
    from .people import order_allowed
    h = household(db, x_dokko_key, create=False)
    if not h:
        raise HTTPException(404)
    o = db.get(Order, oid)
    if not o or o.household_id != h.id or not order_allowed(db, current_user(request, db), o.member_id):
        raise HTTPException(404)
    out = track_for_family(db, o)
    if o.agent_id:
        t = db.get(PartnerUser, o.agent_id)
        if t:
            out["agent"] = {"name": t.name or "Your technician", "phone": t.phone}
    return out


@r.get("/orders")
def list_orders(request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key, create=False)
    if not h:
        return {"orders": []}
    from .auth import current_user
    from .people import order_allowed
    u = current_user(request, db)
    rows = db.scalars(select(Order).options(joinedload(Order.store))
                      .where(Order.household_id == h.id).order_by(Order.created.desc()).limit(50)).all()
    return {"orders": [order_json(o) for o in rows if order_allowed(db, u, o.member_id)]}


class RateReq(BaseModel):
    rating: int = Field(ge=1, le=5)
    tags: list[str] = []
    note: str = ""


def needs_fasting(o: Order) -> bool:
    if o.kind != "lab":
        return False
    from .seed import TESTS
    return any((TESTS.get(str(i.get("code") or "").lower(), (0, 0, 0, False))[3]) or "fast" in str(i.get("prep", "")).lower()
               or re.search(r"(?i)fasting|lipid|cholesterol|triglycer", str(i.get("name", ""))) for i in (o.items or []))


class FastReq(BaseModel):
    since: str = ""     # "21:30", when they last ate


@r.post("/orders/{oid}/fasting")
def fasting(oid: str, body: FastReq, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    """'I have been fasting since 9:30 PM': said once in the app, so the technician does not have to ask at the door."""
    h = household(db, x_dokko_key, create=False)
    o = db.get(Order, oid)
    from .auth import current_user as _cu
    from .people import order_allowed as _oa
    if not h or not o or o.household_id != h.id or not _oa(db, _cu(request, db), o.member_id, write=True):
        raise HTTPException(404)
    if not needs_fasting(o) or o.status in ("collected", "processing", "ready", "cancelled"):
        raise HTTPException(409, "This booking does not need fasting now.")
    since = body.since.strip()
    if since and not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", since):
        raise HTTPException(400, "Time as HH:MM")
    o.timeline = (o.timeline or []) + [{"s": "fasting_ok", "t": now(), "since": since}]
    return order_json(o)


@r.post("/orders/{oid}/rate")
def rate(oid: str, body: RateReq, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key, create=False)
    o = db.get(Order, oid)
    from .auth import current_user as _cu
    from .people import order_allowed as _oa
    if not h or not o or o.household_id != h.id or not _oa(db, _cu(request, db), o.member_id, write=True):
        raise HTTPException(404)
    steps, i = _status(o)
    if i < len(steps) - 1:
        raise HTTPException(409, "you can rate once the order is delivered")
    first = o.rating is None
    o.rating, o.rating_tags, o.rating_note = body.rating, [t[:30] for t in body.tags][:8], body.note[:400]
    s = o.store
    if s and first:
        s.rating = round((s.rating * s.rating_n + body.rating) / (s.rating_n + 1), 2)
        s.rating_n += 1
    return order_json(o)


# What a family actually has an opinion about after a home collection. Kept short, because a list of twenty
# tags is a list nobody reads; kept concrete, because "good service" tells the lab nothing it can act on.
VISIT_TAGS_GOOD = ["On time", "Gentle", "Polite", "Clean and careful", "Explained everything"]
VISIT_TAGS_BAD = ["Late", "Rushed", "Several attempts", "Careless with hygiene", "Hard to reach"]


@r.get("/visit-tags")
def visit_tags():
    return {"good": VISIT_TAGS_GOOD, "bad": VISIT_TAGS_BAD}


class VisitRateReq(BaseModel):
    rating: int = Field(ge=1, le=5)
    tags: list[str] = []
    note: str = ""


@r.post("/orders/{oid}/visit-rating")
def rate_visit(oid: str, body: VisitRateReq, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    """How the home collection itself went. Separate from the store rating, which is about the report.

    A family has a clear and immediate opinion about the person who stood at their door with a needle, and it
    is not the opinion they will have two days later about a PDF. Folding the two into one star would hide
    both: a gentle phlebotomist at a slow lab, and the reverse, would score the same."""
    from api.models import PartnerUser

    h = household(db, x_dokko_key, create=False)
    o = db.get(Order, oid)
    from .auth import current_user as _cu
    from .people import order_allowed as _oa
    if not h or not o or o.household_id != h.id or not _oa(db, _cu(request, db), o.member_id, write=True):
        raise HTTPException(404)
    if o.kind != "lab" or not o.agent_id:
        raise HTTPException(400, "There was no home visit on this booking.")
    if not o.done_at:
        raise HTTPException(409, "You can rate the visit once the sample has been collected.")
    if o.visit_rating is not None:
        raise HTTPException(409, "You have already rated this visit.")
    known = set(VISIT_TAGS_GOOD + VISIT_TAGS_BAD)
    o.visit_rating = body.rating
    o.visit_tags = [t for t in body.tags if t in known][:5]
    o.visit_note = body.note[:400]
    t = db.get(PartnerUser, o.agent_id)
    if t:
        # A running mean, so one bad morning does not define somebody and a long good record is not erased.
        t.rating = round(((t.rating or 0) * (t.rating_n or 0) + body.rating) / ((t.rating_n or 0) + 1), 2)
        t.rating_n = (t.rating_n or 0) + 1
    return order_json(o)


@r.post("/orders/{oid}/cancel")
def cancel(oid: str, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key, create=False)
    o = db.get(Order, oid)
    from .auth import current_user as _cu
    from .people import order_allowed as _oa
    if not h or not o or o.household_id != h.id or not _oa(db, _cu(request, db), o.member_id, write=True):
        raise HTTPException(404)
    steps, i = _status(o)
    if i >= 3 or (o.kind == "shop" and i >= 2) or o.status in ("cancelled", "return_requested", "returned", "refunded"):
        raise HTTPException(409, "We've packed your bag, so it can't be cancelled now. You can decline it at the door, or return unused items within 7 days." if o.kind == "shop" else "already out for delivery")
    o.status = "cancelled"
    o.timeline = (o.timeline or []) + [{"s": "cancelled", "t": now()}]
    from .bagshop import restock
    from .desk import order_return
    restock(db, o)
    order_return(db, o)
    return order_json(o)


# ---- labs -----------------------------------------------------------------------------------------------------------
class LabReq(Loc):
    tests: list[str]
    home: bool = False


@r.post("/labs/quotes")
def lab_quotes(body: LabReq, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    """Estimate for a set of tests at nearby labs: per-test prices, total, fasting needs, turnaround and home collection."""
    h = household(db, x_dokko_key, create=False)
    la, lo, cty, approx = resolve_loc(db, body, h)
    codes = [c for c in body.tests if c in TESTS]
    rows = db.scalars(select(Store).where(Store.kind == "lab", Store.active == True, Store.verified == True)).all()  # noqa: E712
    near = sorted(((d, s) for d, s in ((km(la, lo, s.lat, s.lng), s) for s in rows) if d <= NEAR_KM * (2 if approx else 1)), key=lambda x: x[0])[:8]
    ids = [s.id for _, s in near]
    tests = db.scalars(select(LabTest).where(LabTest.store_id.in_(ids), LabTest.code.in_(codes))).all() if ids and codes else []
    by = {}
    for t in tests:
        by.setdefault(t.store_id, {})[t.code] = t
    res = []
    for d, s in near:
        tv = by.get(s.id, {})
        lines = [{"code": c, "name": tv[c].name, "price": tv[c].price, "tat": tv[c].tat_hours, "fasting": tv[c].fasting} for c in codes if c in tv]
        missing = [TESTS[c][0] for c in codes if c not in tv]
        sub = sum(l["price"] for l in lines)
        fee = s.collection_fee if body.home and s.home_collection else 0
        res.append({**store_json(s, d), "lines": lines, "missing": missing, "subtotal": sub, "fee": fee, "total": sub + fee, "complete": not missing,
                    "fasting": any(l["fasting"] for l in lines), "tatHours": max([l["tat"] for l in lines] or [0]),
                    "slots": _slots(any(l["fasting"] for l in lines)), "typical": sum(TESTS[c][1] for c in codes)})
    comp = [x for x in res if x["complete"] and (not body.home or x["home"])] or res
    tags = {}
    if comp:
        for label, fn in (("Cheapest", lambda x: x["total"]), ("Nearest", lambda x: x["km"]), ("Fastest report", lambda x: x["tatHours"]), ("Best rated", lambda x: -x["rating"])):
            if len(comp) < 2:
                break
            best = min(comp, key=fn)
            if label == "Best rated" and (best.get("ratingN") or 0) < 3:
                continue
            tags.setdefault(best["id"], []).append(label)
    for x in res:
        x["tags"] = tags.get(x["id"], []) + (["NABL"] if x["licence"].startswith("NABL") else [])
        x["score"] = round(100 - x["total"] / max(1, min(c["total"] for c in comp)) * 30 - x["km"] * 2 + x["rating"] * 4 - (40 if not x["complete"] else 0) - (15 if body.home and not x["home"] else 0), 1)
    res.sort(key=lambda x: -x["score"])
    return {"city": cty, "approx": approx, "tests": [{"code": c, "name": TESTS[c][0], "typical": TESTS[c][1], "fasting": TESTS[c][3]} for c in codes],
            "labs": res, "recommended": res[0]["id"] if res else None}


def _slots(fasting: bool = False):
    """Home-collection slots in Indian time. A fasting test is drawn in the morning, so evenings are not offered."""
    import datetime as _d
    t = _d.datetime.now(_d.timezone(_d.timedelta(hours=5, minutes=30))).replace(tzinfo=None)   # slots are Indian time
    base = t.replace(minute=0, second=0, microsecond=0)
    out = []
    for dayoff in (0, 1, 2):
        for hr in ((6, 7, 8, 9, 10) if fasting else (6, 7, 8, 9, 10, 16, 17)):
            when = base.replace(hour=hr) + __import__("datetime").timedelta(days=dayoff)
            if (when - t).total_seconds() > 3 * 3600:
                out.append(when.strftime("%a %d %b · %I:%M %p").replace(" 0", " "))
    return out[:21]   # the next three days in full, so the app can lay them out as a grid (was the first 10)


@r.get("/labs/tests")
def lab_tests(db: Session = Depends(get_db, scope="function")):
    """Every test with its typical price, and what the catalogue says about it (sample, how many values, a line about it)."""
    from .models import CatalogTest
    try:
        cat = {t.code: t for t in db.scalars(select(CatalogTest)).all()}
    except Exception:
        cat = {}
    out = []
    for c, v in TESTS.items():
        t = cat.get(c)
        out.append({"code": c, "name": v[0], "typical": v[1], "tat": v[2], "fasting": v[3],
                    "sample": (t.sample if t else "") or "Blood", "values": (t.values if t else 1) or 1, "about": (t.about if t else "") or ""})
    return {"tests": out}


# ---- AI -------------------------------------------------------------------------------------------------------------
@r.post("/ai/analyze")
async def analyze(request: Request, kind: str = Form("report"), text: str = Form(""), context: str = Form("{}"), consent: str = Form("0"),
                  file: UploadFile | None = File(None), db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    if consent not in ("1", "true", "yes"):
        raise HTTPException(400, "consent required: the document leaves the device for analysis")
    from .auth import current_user as _cu
    from .people import ai_gate
    _u = _cu(request, db)
    ai_gate(db, _u.id if _u else None)
    h = household(db, x_dokko_key)
    if not h:
        raise HTTPException(400, "missing household key")
    cap = fair_use() if free_now() else AI_CAP.get(plan_of(h), 3)   # free for families: a fair-use allowance, not unlimited
    used = db.scalar(select(func.count(AiJob.id)).where(AiJob.household_id == h.id, AiJob.t > now() - 30 * 86400, AiJob.engine == "claude")) or 0
    data, mime = None, ""
    if file is not None:
        data = await file.read()
        mime = (file.content_type or "application/octet-stream").split(";")[0]
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "file too large (15 MB max)")
        if not (mime == "application/pdf" or mime.startswith("image/") or mime.startswith("text/")):
            raise HTTPException(415, "PDF, photo or text only")
    if not data and not text.strip():
        raise HTTPException(400, "nothing to analyse")
    try:
        import json
        ctx = json.loads(context or "{}")
    except Exception:
        ctx = {}
    kind = kind if kind in DOC_KINDS else "report"
    today = docs_today(db, h)
    day_full = bool(AI_DAY_DOCS) and today >= AI_DAY_DOCS
    capped = AI.available() and (used >= cap or day_full)
    budget_note = (f"That is {AI_DAY_DOCS} documents read today — smart reading rests until midnight. The basic reader was used; "
                   "nothing is lost, and you can read this one again tomorrow.") if day_full else ""
    if not capped and AI.available():
        try:
            ai_budget(db, h)
        except HTTPException as e:   # out of today's tokens: the basic reader still works, nothing is lost
            capped, budget_note = True, str(e.detail)
    # The reading itself is a synchronous call to the model provider. This handler is `async def`, so running it
    # here would block the event loop — and with one container that means every other request in flight, the
    # health check included, waits for one person's document. run_in_threadpool keeps the loop free.
    def _read():
        if kind == "policy":
            if capped:
                return {"engine": "local", "kind": "policy", "readable": False, "ms": 0, "warnings": [budget_note or f"Monthly smart-reading limit reached ({cap}). Enter the key terms yourself."]}
            txt = text or ""
            if data and (mime.startswith("text/")):
                txt = data.decode("utf-8", "ignore")
            return AI.analyze_policy(None if mime.startswith("text/") else data, mime, txt)
        if kind == "card":
            if capped:
                return {"engine": "local", "kind": "card", "readable": False, "fields": {}, "ms": 0,
                        "warnings": [budget_note or f"Monthly smart-reading limit reached ({cap}). Fill in the details yourself."]}
            return AI.analyze_card(data, mime)
        return AI.analyze(kind, data, mime, text, ctx, force_local=capped)

    try:
        out = await run_in_threadpool(_read)
        if capped:
            out["warnings"] = list(out.get("warnings", [])) + [budget_note or f"Monthly AI limit reached ({cap}); the basic reader was used."]
    except Exception as e:
        db.add(_job(h, kind, "error", ok=False))
        print("[ai] analysis failed:", str(e)[:300], flush=True)  # details stay in the server log
        raise HTTPException(500, "We could not read this document right now. Please try again in a few minutes.")
    db.add(_job(h, kind, out["engine"], ms=out["ms"], findings=len(out.get("findings", [])) + len(out.get("medicines", [])) + len(out.get("fields", {}))))
    out["quota"] = {"used": used + (1 if out["engine"] == "claude" else 0), "cap": cap, "plan": h.plan,
                    "today": docs_today(db, h), "dayCap": AI_DAY_DOCS}
    # what the browser sees: no provider or model names
    out["engine"] = "ai" if out["engine"] == "claude" else "local"
    out.pop("model", None)
    return out


class AskIn(BaseModel):
    question: str = ""
    context: dict = {}
    member: str = ""
    lang: str = ""      # the question's language as the app read it from the script (ta, te, hi, ...); empty for Latin letters


class Beacon(BaseModel):
    kind: str = "web"
    phone: bool = False
    ttfb: int = 0
    dcl: int = 0
    load: int = 0
    ready: int = 0
    lcp: int = 0
    cls: float = 0
    conn: str = ""
    sw: bool = False


@r.post("/beacon", status_code=204)
def beacon(body: Beacon, request: Request, db: Session = Depends(get_db, scope="function")):
    """Anonymous page-speed sample from the app. No key, no identity, no content — only timings, capped and clamped."""
    from .auth import limit
    from .models import PerfSample
    limit(request, "beacon", 30, 600)
    c = lambda v: max(0, min(int(v or 0), 120000))  # noqa: E731
    db.add(PerfSample(kind=body.kind if body.kind in ("web", "android", "ios") else "web", phone=bool(body.phone), ttfb=c(body.ttfb), dcl=c(body.dcl), load=c(body.load),
                      ready=c(body.ready), lcp=c(body.lcp), cls=max(0, min(int(float(body.cls or 0) * 1000), 10000)), conn=re.sub(r"[^a-z0-9-]", "", str(body.conn or "").lower())[:12], sw=bool(body.sw)))
    db.query(PerfSample).filter(PerfSample.t < now() - 30 * 86400).delete()
    return Response(status_code=204)


# daily token budget per family (and a global one for the bill), on top of the monthly per-feature counts
LAUNCH_DAY_TOKENS = int(os.getenv("AI_DAY_TOKENS_LAUNCH", "400000"))      # per family per day while the launch period runs
AI_DAY_DOCS = int(os.getenv("AI_DAY_DOCS", "10"))                        # documents a family can have read by the AI in one day
AI_DAY_TOKENS = {"free": int(os.getenv("AI_DAY_TOKENS_FREE", "80000")), "family": int(os.getenv("AI_DAY_TOKENS_FAMILY", "400000")), "plus": int(os.getenv("AI_DAY_TOKENS_PLUS", "1500000"))}
AI_DAY_TOKENS_ALL = int(os.getenv("AI_DAY_TOKENS_ALL", "40000000"))


def _ist_midnight() -> int:
    from zoneinfo import ZoneInfo
    return int(datetime.now(ZoneInfo("Asia/Kolkata")).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


DOC_KINDS = ("report", "prescription", "card", "policy")


def docs_today(db, h) -> int:
    """Documents this family has had read by the AI since midnight IST (questions and insights have their own limits)."""
    return db.scalar(select(func.count(AiJob.id)).where(AiJob.household_id == h.id, AiJob.t >= _ist_midnight(),
                                                        AiJob.engine == "claude", AiJob.kind.in_(DOC_KINDS))) or 0


def ai_budget(db, h) -> None:
    """429 when this family (or the whole service) has spent today's token allowance. Resets at midnight IST."""
    t0 = _ist_midnight()
    mine = db.scalar(select(func.coalesce(func.sum(AiJob.tin + AiJob.tout), 0)).where(AiJob.household_id == h.id, AiJob.t >= t0)) or 0
    # while everything is free, one generous daily allowance for every family — an abuse guard, not a plan gate
    cap = LAUNCH_DAY_TOKENS if free_now() else AI_DAY_TOKENS.get(h.plan, AI_DAY_TOKENS["free"])
    if mine >= cap:
        raise HTTPException(429, "Today's smart-reading allowance for your family is used up; it resets at midnight. Everything you add is still saved and read tomorrow.")
    total = db.scalar(select(func.coalesce(func.sum(AiJob.tin + AiJob.tout), 0)).where(AiJob.t >= t0)) or 0
    if total >= AI_DAY_TOKENS_ALL:
        raise HTTPException(503, "Smart reading is resting for today; your records are saved and will be read tomorrow.")


def _job(h, kind: str, engine: str, ms: int = 0, ok: bool = True, findings: int = 0) -> AiJob:
    tin, tout = AI.take_usage()
    return AiJob(household_id=h.id, kind=kind, engine=engine, ms=ms, ok=ok, findings=findings, tin=tin, tout=tout)


def _ai_quota(db, h, kind: str, caps: dict) -> tuple[int, int]:
    cap = caps.get(plan_of(h), list(caps.values())[0])
    used = db.scalar(select(func.count(AiJob.id)).where(AiJob.household_id == h.id, AiJob.t > now() - 30 * 86400, AiJob.kind == kind, AiJob.engine == "claude")) or 0
    return used, cap


_TONGUE = {"ta": "Tamil", "te": "Telugu", "hi": "Hindi", "kn": "Kannada", "ml": "Malayalam", "bn": "Bengali",
           "gu": "Gujarati", "pa": "Punjabi", "or": "Odia", "mr": "Marathi"}
_SCRIPTS = (("ta", 0x0B80, 0x0BFF), ("te", 0x0C00, 0x0C7F), ("hi", 0x0900, 0x097F), ("kn", 0x0C80, 0x0CFF),
            ("ml", 0x0D00, 0x0D7F), ("bn", 0x0980, 0x09FF), ("gu", 0x0A80, 0x0AFF), ("pa", 0x0A00, 0x0A7F), ("or", 0x0B00, 0x0B7F))


def _reply_lang(q: str, hint: str = "") -> str:
    """The answer comes back in the language the question was asked in. An Indian script in the question decides it
    (Devanagari is read as Hindi, but the model is told to match the question, so Marathi stays Marathi); a question in
    Latin letters gets no instruction and the model answers in kind. Hindi was left out before 7 Dec 2026."""
    code = next((k for k, lo, hi in _SCRIPTS if any(lo <= ord(ch) <= hi for ch in q)), "")
    if code:
        return f"\n\n(Reply in the same language as this question ({_TONGUE[code]}), in simple everyday words.)"
    tongue = _TONGUE.get((hint or "").strip().lower())   # an app from before 7 Dec still sends its own language
    return f"\n\n(Reply in {tongue}, in simple everyday words.)" if tongue else ""


def _ask_gate(body, request: Request, db: Session, x_dokko_key):
    """Everything /ai/ask checks before the assistant is called. Returns (household, question, used, cap, early): early is
    an answer to send straight back (an emergency line when the assistant cannot be used), else None."""
    from . import agent
    h = household(db, x_dokko_key)
    if not h:
        raise HTTPException(400, "missing household key")
    q = body.question.strip()
    if len(q) < 3:
        raise HTTPException(400, "Ask a question first.")
    red = agent.red(q) or agent.self_harm(q)
    blank = {"answer": "", "sources": [], "actions": [], "urgent": False, "focus": [], "commands": []}
    from .auth import current_user as _cu
    from .people import ai_gate
    try:
        u0 = _cu(request, db)
        ai_gate(db, u0.id if u0 else None)
    except HTTPException:
        if red:   # the emergency line needs no AI and no consent
            return h, q, 0, 0, agent.guard(q, blank)
        raise
    if not agent.enabled():
        if red:   # an emergency never waits on the assistant being switched on
            return h, q, 0, 0, agent.guard(q, blank)
        raise HTTPException(503, "The health assistant is not available right now.")
    try:
        ai_budget(db, h)
    except HTTPException:
        if red:
            return h, q, 0, 0, agent.guard(q, blank)
        raise
    used, cap = _ai_quota(db, h, "ask", agent.ASK_CAP)
    if used >= cap and red:
        return h, q, used, cap, agent.guard(q, blank)
    if used >= cap:
        raise HTTPException(429, f"You have used this month's {cap} questions. They reset on the 1st." if free_now() else f"You have used this month's {cap} questions on the {h.plan} plan. Upgrade in Family & Privacy → Plan for more.")
    return h, q, used, cap, None


@r.post("/ai/ask")
def ai_ask(body: AskIn, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    """A question about the family's own records. The app sends structured context, never documents."""
    from . import agent
    h, q, used, cap, early = _ask_gate(body, request, db, x_dokko_key)
    if early is not None:
        return early
    return _ask_answer(db, h, q, used, cap, body)


def _ask_answer(db: Session, h, q: str, used: int, cap: int, body) -> dict:
    """The answer in one piece (/ai/ask, and urgent questions on /ai/ask/stream), logged against the month's questions.
    An urgent question still gets the emergency line when the assistant fails (7 Dec 2026); before, it got an error."""
    from . import agent
    t0 = time.time()
    try:
        out = agent.ask(q + _reply_lang(q, body.lang), body.context)
    except Exception as e:
        AI._fail("health assistant", e)
        db.add(_job(h, "ask", "error", ok=False))
        if agent.red(q) or agent.self_harm(q):
            return agent.guard(q, {"answer": "", "sources": [], "actions": [], "urgent": False, "focus": [], "commands": []})
        raise HTTPException(502, "The health assistant could not answer right now. Please try again in a minute.")
    db.add(_job(h, "ask", "claude", ms=int((time.time() - t0) * 1000)))
    out["quota"] = {"used": used + 1, "cap": cap, "plan": h.plan}
    return out


@r.post("/ai/ask/stream")
def ai_ask_stream(body: AskIn, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    """/ai/ask, sent while it is written (7 Dec 2026), so the answer appears word by word instead of after a long wait.
    One JSON object per line: {"t":"delta","answer": the answer so far} ..., then {"t":"done", ...the /ai/ask reply} or
    {"t":"error","detail":...}. Every check /ai/ask makes happens first and fails as a normal HTTP error. Emergency and
    self-harm questions are answered in one piece, with the emergency line first."""
    from fastapi.responses import StreamingResponse
    from . import agent
    from .db import session as _session
    h, q, used, cap, early = _ask_gate(body, request, db, x_dokko_key)
    line = lambda d: (json.dumps(d, ensure_ascii=False) + "\n").encode()   # noqa: E731
    hdr = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    if early is None and (agent.red(q) or agent.self_harm(q)):
        early = _ask_answer(db, h, q, used, cap, body)
    if early is not None:
        return StreamingResponse(iter([line({"t": "done", **early})]), media_type="application/x-ndjson", headers=hdr)
    hid, plan, prompt, ctx = h.id, h.plan, q + _reply_lang(q, body.lang), body.context

    def gen():
        meter, t0, ok = {}, time.time(), False
        try:
            for kind, val in agent.ask_stream(prompt, ctx, meter):
                if kind == "delta":
                    yield line({"t": "delta", "answer": val})
                else:
                    ok = True
                    yield line({"t": "done", **val, "quota": {"used": used + 1, "cap": cap, "plan": plan}})
        except Exception as e:  # noqa: BLE001
            AI._fail("health assistant", e)
            yield line({"t": "error", "detail": "The health assistant could not answer right now. Please try again in a minute."})
        finally:
            try:
                with _session() as s:
                    s.add(AiJob(household_id=hid, kind="ask", engine="claude" if ok else "error", ms=int((time.time() - t0) * 1000), ok=ok,
                                findings=0, tin=int(meter.get("in", 0)), tout=int(meter.get("out", 0))))
            except Exception as e:  # noqa: BLE001
                print(f"[ask/stream] could not log the job: {e}", flush=True)

    return StreamingResponse(gen(), media_type="application/x-ndjson", headers=hdr)


_QUESTION = re.compile(r"(?i)(\?\s*$|^\s*(what|why|how|when|which|who|where|whose|is|are|was|were|can|could|should|shall|will|would|do|does|did|has|have|may|might|explain|tell me|meaning)\b|என்ன|ஏன்|எப்படி|எப்போது|எந்த|யார்|ఏమి|ఏం|ఎందుకు|ఎలా|ఎప్పుడు|ఏ |ఎవరు|क्या|क्यों|कैसे|कैसा|कैसी|कब|कौन|कहाँ|कितना|कितनी)")


class IntentIn(BaseModel):
    text: str = Field("", max_length=600)
    people: list[dict] = Field(default_factory=list, max_length=16)
    person: str = Field("", max_length=40)
    lang: str = Field("", max_length=8)


@r.post("/ai/intent")
def ai_intent(body: IntentIn, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    """"Just tell us": what one spoken or typed sentence asks the app to do. It only ever returns a draft for a card; nothing is
    saved here. Urgent words are answered at once. The usual sentence is read by word rules (no AI, no consent needed); the
    assistant is used only when those cannot read it, the family has allowed AI, and the budget allows."""
    from . import agent
    from .auth import limit as _limit
    _limit(request, "ai-intent", 90, 600)
    text = re.sub(r"\s+", " ", body.text).strip()
    if len(text) < 2:
        raise HTTPException(400, "Say or type what you need.")
    people = [{"id": str(p.get("id") or "")[:40], "name": str(p.get("name") or "")[:60], "rel": str(p.get("rel") or "")[:24], "self": bool(p.get("self"))} for p in body.people if isinstance(p, dict) and p.get("id")]
    if agent.red(text) or agent.self_harm(text):
        return {"intent": "urgent", "heard": text, "message": agent.HELPLINE if agent.self_harm(text) else agent.EMERGENCY, "self_harm": agent.self_harm(text)}
    out = agent.parse_local(text, people, body.person)
    # a plain question goes straight to the answer: asking the assistant what kind of message it is first added about
    # three seconds before every answer (7 Dec 2026). Commands phrased in unusual words still get the assistant's help.
    if out["intent"] == "ask" and agent.enabled() and len(text.split()) >= 3 and not _QUESTION.search(text):
        h = household(db, x_dokko_key)
        try:
            from .auth import current_user as _cu
            from .people import ai_gate
            u0 = _cu(request, db)
            ai_gate(db, u0.id if u0 else None)
            if h:
                ai_budget(db, h)
                t0 = time.time()
                out = agent.intent_ai(text, people, body.person)
                db.add(_job(h, "intent", "claude", ms=int((time.time() - t0) * 1000)))
        except HTTPException:
            pass          # no consent or no budget: the sentence simply goes to the usual question flow
        except Exception as e:
            AI._fail("intent", e)
            if h:
                db.add(_job(h, "intent", "error", ok=False))
            out = {"intent": "ask"}
    out["heard"] = text
    return out


@r.post("/ai/insight")
def ai_insight(body: AskIn, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    """Daily insight for one person; cached by day and by the records it was made from."""
    from . import agent
    h = household(db, x_dokko_key)
    if not h:
        raise HTTPException(400, "missing household key")
    if not agent.enabled():
        raise HTTPException(503, "Insights are not available right now.")
    from .auth import current_user as _cu
    from .people import ai_gate
    _u = _cu(request, db)
    ai_gate(db, _u.id if _u else None)
    key = f"{h.id}:{body.member[:32]}:{agent.ctx_key(body.context)}"
    hit = db.get(AiCache, key)
    if hit:
        return {**hit.value, "cached": True}
    ai_budget(db, h)
    used, cap = _ai_quota(db, h, "insight", agent.INSIGHT_CAP)
    if used >= cap:
        raise HTTPException(429, "This month's insights are used up; they reset on the 1st." if free_now() else f"This month's insights on the {h.plan} plan are used up. Upgrade in Family & Privacy → Plan.")
    t0 = time.time()
    try:
        out = agent.insight(body.context)
    except Exception as e:
        AI._fail("daily insight", e)
        db.add(_job(h, "insight", "error", ok=False))
        raise HTTPException(502, "Insights could not be prepared right now.")
    db.add(_job(h, "insight", "claude", ms=int((time.time() - t0) * 1000)))
    db.merge(AiCache(key=key, household_id=h.id, value=out))
    db.query(AiCache).filter(AiCache.t < now() - 2 * 86400).delete()
    return {**out, "cached": False}


class MedCheckIn(BaseModel):
    context: dict = {}
    member: str = ""


@r.post("/ai/medcheck")
def ai_medcheck(body: MedCheckIn, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    """Medicine-safety check for one person: interactions, duplicates, allergy clashes, timing. Cached per medicine list per day."""
    from . import agent
    h = household(db, x_dokko_key)
    if not h:
        raise HTTPException(400, "missing household key")
    meds = body.context.get("medicines") or []
    if not meds:
        return {"alerts": [], "duplicates": [], "timing": [], "ok": True, "cached": False}
    # local checks first: an allergy named in a medicine's name, or the same medicine twice, never waits for the model,
    # and still runs when the model is off, over quota or failing (the family then sees a "limited" check, not nothing)
    allergies = [str(a).lower() for a in (body.context.get("allergies") or [])]
    local = [{"level": "stop", "about": [m.get("name", "")], "title": "Listed allergy", "detail": f"{m.get('name', '')} matches an allergy on this profile ({a}). Please don't take it until you've spoken to the doctor or pharmacist."}
             for m in meds for a in allergies if a and len(a) > 3 and a in str(m.get("name", "") + " " + m.get("generic", "")).lower()]
    seen_n: dict[str, str] = {}
    dups = []
    for m in meds:
        nm = str(m.get("name", "")).strip()
        k = re.sub(r"[^a-z]", "", (nm.lower().split() or [""])[0])
        if len(k) > 3 and k in seen_n and seen_n[k] != nm:
            dups.append({"ingredient": k.capitalize(), "medicines": [seen_n[k], nm]})
        seen_n.setdefault(k, nm)

    def limited(why: str) -> dict:
        return {"alerts": local, "duplicates": dups[:2], "timing": [], "ok": not local and not dups, "cached": False, "limited": True, "why": why}

    if not agent.enabled():
        return limited("off")
    from .auth import current_user as _cu
    from .people import ai_gate
    _u = _cu(request, db)
    try:
        ai_gate(db, _u.id if _u else None)
    except HTTPException:
        return limited("gate")
    key = f"{h.id}:medcheck:{body.member[:32]}:{agent.ctx_key(body.context)}"
    hit = db.get(AiCache, key)
    if hit:
        out = dict(hit.value)
        out["alerts"] = local + [a for a in out.get("alerts", []) if a.get("title") != "Listed allergy"]
        return {**out, "cached": True}
    ai_budget(db, h)
    used, cap = _ai_quota(db, h, "insight", agent.INSIGHT_CAP)
    if used >= cap:
        return limited("quota")
    t0 = time.time()
    try:
        out = AI.medcheck(body.context)
    except Exception as e:
        AI._fail("medicine check", e)
        db.add(_job(h, "insight", "error", ok=False))
        return limited("error")
    db.add(_job(h, "insight", "claude", ms=int((time.time() - t0) * 1000)))
    out["alerts"] = local + out.get("alerts", [])
    out["duplicates"] = out.get("duplicates") or dups[:2]
    out["ok"] = not any(a["level"] != "note" for a in out["alerts"])
    db.merge(AiCache(key=key, household_id=h.id, value=out))
    return {**out, "cached": False}


# ---- seasonal, videos, plans ----------------------------------------------------------------------------------------
@r.get("/seasonal")
def seasonal(month: int | None = None, region: str = "IN", db: Session = Depends(get_db, scope="function")):
    m = month or datetime.now().month
    rows = db.scalars(select(Seasonal).where(Seasonal.active == True)).all()  # noqa: E712
    out = [x for x in rows if m in (x.months or []) and x.region in (region, "IN")]
    out.sort(key=lambda x: {"high": 0, "medium": 1, "low": 2}.get(x.risk, 3))
    return {"month": m, "region": region, "items": [{"id": x.id, "disease": x.disease, "emoji": x.emoji, "risk": x.risk, "summary": x.summary, "symptoms": x.symptoms,
                                                     "prevention": x.prevention, "seeDoctor": x.see_doctor, "source": x.source, "months": x.months} for x in out]}


@r.get("/videos")
def videos(db: Session = Depends(get_db, scope="function")):
    rows = db.scalars(select(Video).where(Video.active == True).order_by(Video.sort)).all()  # noqa: E712
    return {"videos": [{"id": v.id, "topic": v.topic, "title": v.title, "channel": v.channel, "yt": v.yt, "lang": v.lang, "minutes": v.minutes, "source": v.source} for v in rows]}


def _upi_on() -> bool:
    from .upipay import enabled
    return enabled()


@r.get("/plans")
def plans(db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key, create=False)
    rows = db.scalars(select(Plan).where(Plan.active == True).order_by(Plan.sort)).all()  # noqa: E712
    subs = db.scalars(select(Subscription).where(Subscription.household_id == h.id).order_by(Subscription.started.desc()).limit(12)).all() if h else []
    L = launch_state()
    return {"plans": [{"code": p.code, "name": p.name, "month": 0 if L["free"] else p.price_month, "year": 0 if L["free"] else p.price_year,
                       "members": p.members, "features": p.features, "listMonth": p.price_month, "listYear": p.price_year} for p in rows],
            "launch": L, "current": plan_of(h), "until": None if L["free"] else (h.plan_until if h else None), "provider": "razorpay" if os.getenv("RAZORPAY_KEY_ID") else (_upi_on() and "upi") or ("soon" if os.getenv("APP_ENV", "production") == "production" else "demo"),
            "keyId": os.getenv("RAZORPAY_KEY_ID", ""),
            "history": [{"id": s.id, "plan": s.plan, "period": s.period, "amount": s.amount, "status": s.status, "started": s.started, "renews": s.renews, "invoice": s.invoice_no, "provider": s.provider} for s in subs]}


class SubReq(BaseModel):
    plan: str
    period: str = "month"
    paymentId: str = ""
    orderId: str = ""
    signature: str = ""


@r.post("/subscribe")
def subscribe(body: SubReq, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    """Demo mode: activates at once and issues an invoice number. With Razorpay keys: creates/validates a payment first."""
    h = household(db, x_dokko_key)
    if not h:
        raise HTTPException(400, "missing household key")
    p = db.get(Plan, body.plan)
    if not p or not p.active:
        raise HTTPException(404, "plan not found")
    if free_now():
        from .launch import free_words
        raise HTTPException(400, free_words())
    amount = p.price_year if body.period == "year" else p.price_month
    provider = "demo"
    ref = ""
    if amount > 0 and not os.getenv("RAZORPAY_KEY_ID") and os.getenv("APP_ENV", "production") == "production":
        # a paid plan can only be activated by a verified payment; without a payment provider nothing is switched
        raise HTTPException(503, "Pay by UPI from the plan page; the plan switches as soon as the payment is confirmed." if _upi_on() else "Paid plans open soon. You stay on the Free plan until online payment is live.")
    if os.getenv("RAZORPAY_KEY_ID") and amount > 0:
        from .payments import create_order, verify_payment
        if not body.paymentId:
            return {"action": "pay", **create_order(amount, f"{h.id}:{p.code}:{body.period}")}
        if not verify_payment(body.orderId, body.paymentId, body.signature):
            raise HTTPException(400, "payment signature invalid")
        provider, ref = "razorpay", body.paymentId
    days = 365 if body.period == "year" else 30
    start = max(now(), h.plan_until or 0) if h.plan == p.code else now()
    h.plan, h.plan_until = p.code, (start + days * 86400 if amount > 0 else None)
    n = (db.scalar(select(func.count(Subscription.id))) or 0) + 1
    sub = Subscription(household_id=h.id, plan=p.code, period=body.period, amount=amount, status="active", provider=provider, provider_ref=ref,
                       renews=h.plan_until, invoice_no=f"UH-{time.strftime('%Y%m')}-{n:05d}")
    db.add(sub)
    return {"ok": True, "plan": h.plan, "until": h.plan_until, "invoice": sub.invoice_no, "amount": amount, "provider": provider}


@r.get("/hospitals")
def hospitals(lat: float | None = None, lng: float | None = None, city: str | None = None, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key, create=False)
    la, lo, cty, approx = resolve_loc(db, Loc(lat=lat, lng=lng, city=city), h)
    rows = db.scalars(select(Store).where(Store.kind == "hospital", Store.active == True, Store.verified == True)).all()  # noqa: E712
    lim = NEAR_KM * (2 if approx else 1)
    near = sorted(((d, s) for d, s in ((km(la, lo, s.lat, s.lng), s) for s in rows) if d <= lim), key=lambda x: x[0])[:5]
    from .consult import next_free
    out = []
    for d, s in near:
        j = store_json(s, d)
        try:
            j["next"] = next_free(db, s.id)
        except Exception as e:   # the list still shows without the next free time
            print("[hospitals] next free failed:", type(e).__name__, flush=True)
        out.append(j)
    return {"city": cty, "approx": approx, "hospitals": out}
