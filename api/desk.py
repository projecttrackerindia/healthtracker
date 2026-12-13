"""The shop desk (r178): everything a medical shop does at its own counter, not only the orders the app sends.

Counter bills, stock kept per batch (oldest expiry sold first), supplier invoices, expiry returns, the
Schedule H1 register, the month's GST draft and the owner's morning brief. Every figure here comes from the
shop's own bills, batches and invoices; nothing is estimated from anybody else's data.

Money: MRP is per strip and includes GST, as printed. A discount comes off the MRP. GST is then worked back
out of what the customer paid, line by line at that medicine's own rate, so the register and the return agree.
"""
from __future__ import annotations

import csv
import io
import json
import math
import time
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .fieldcrypt import email_key, phone_key
from .db import get_db
from .models import (CatalogMed, CounterBill, Order, PartnerUser, Purchase, StockBatch, StockLevel, Store, StoreItem,
                     Supplier, User, now)
from .partner import me

r = APIRouter(prefix="/api/partner/desk")

MONEY_ROLES = ("owner", "manager")
STAFF_DISCOUNT = 10      # counter staff may give up to this much off; the owner up to OWNER_DISCOUNT
OWNER_DISCOUNT = 25
EXPIRY_DAYS = 60


# ------------------------------------------------------------------------------------------------ helpers
def _shop(db: Session, u: PartnerUser) -> Store:
    s = db.get(Store, u.store_id)
    if not s or s.kind != "pharmacy":
        raise HTTPException(404, "The counter is for medical shops.")
    if u.role == "delivery":
        raise HTTPException(403, "Delivery sees only the orders to take out.")
    return s


def _money(u: PartnerUser) -> None:
    if u.role not in MONEY_ROLES:
        raise HTTPException(403, "Only the owner sees this.")


def _r2(x: float) -> float:
    return round(float(x) + 1e-9, 2)


def _month_now() -> str:
    return date.today().strftime("%Y-%m")


def _months_left(exp: str) -> int:
    """Whole months from this month to the batch's expiry month. Negative once it has expired."""
    if not exp or len(exp) < 7:
        return 999
    y, m = int(exp[:4]), int(exp[5:7])
    t = date.today()
    return (y - t.year) * 12 + (m - t.month)


def _days_left(exp: str) -> int:
    """Days until the last day of the expiry month (a strip marked 03/2026 is good until 31 March)."""
    if not exp or len(exp) < 7:
        return 9999
    y, m = int(exp[:4]), int(exp[5:7])
    last = date(y + (m // 12), m % 12 + 1, 1) - timedelta(days=1)
    return (last - date.today()).days


def _phone10(p: str) -> str:
    d = "".join(ch for ch in (p or "") if ch.isdigit())
    return d[-10:] if len(d) >= 10 else ""


def _catalog(db: Session, skus) -> dict[str, CatalogMed]:
    skus = list({s for s in skus if s})
    if not skus:
        return {}
    return {c.sku: c for c in db.scalars(select(CatalogMed).where(CatalogMed.sku.in_(skus))).all()}


def _batches(db: Session, store_id: str, skus=None) -> list[StockBatch]:
    q = select(StockBatch).where(StockBatch.store_id == store_id)
    if skus is not None:
        q = q.where(StockBatch.sku.in_(list(skus)))
    return list(db.scalars(q.order_by(StockBatch.exp, StockBatch.id)).all())


def _sync_item(db: Session, s: Store, sku: str, name: str = "", mrp: float = 0) -> None:
    """The app's ordering reads StoreItem.stock. Once a medicine has batches, that number is their sum."""
    total = db.scalar(select(func.coalesce(func.sum(StockBatch.qty), 0)).where(
        StockBatch.store_id == s.id, StockBatch.sku == sku, StockBatch.qty > 0)) or 0
    it = db.scalar(select(StoreItem).where(StoreItem.store_id == s.id, StoreItem.sku == sku))
    if not it:
        if not name:
            return
        m = int(round(mrp or 0))
        price = int(round(m * (1 - (s.discount_pct or 0) / 100)))
        it = StoreItem(store_id=s.id, sku=sku, name=name, mrp=m, price=price or m, stock=0)
        db.add(it)
    it.stock = int(total)


def _velocity(db: Session, store_id: str, days: int, end: float | None = None) -> dict[str, float]:
    """Strips sold per sku over the last `days` days (counter bills only, cancelled bills left out)."""
    end = end or time.time()
    rows = db.scalars(select(CounterBill).where(CounterBill.store_id == store_id, CounterBill.cancelled.is_(False),
                                                CounterBill.t >= end - days * 86400, CounterBill.t < end)).all()
    out: dict[str, float] = {}
    for b in rows:
        for ln in b.lines or []:
            out[ln.get("sku")] = out.get(ln.get("sku"), 0) + int(ln.get("qty") or 0)
    return out


def _item_row(db: Session, s: Store, sku: str, name: str, cat: CatalogMed | None, bs: list[StockBatch],
              item: StoreItem | None, level: StockLevel | None, sold30: float, sup_names: dict) -> dict:
    live = [b for b in bs if b.qty > 0]
    qty = sum(b.qty for b in live) if bs else int(item.stock if item else 0)
    reorder = int(level.reorder) if level and level.reorder else 0
    soonest = min((b for b in live), key=lambda b: (b.exp or "9999-99"), default=None)
    days = _days_left(soonest.exp) if soonest else 9999
    per_day = sold30 / 30.0
    status, step = "ok", None
    if soonest and days < 0:
        status = "expired"
    elif soonest and days <= EXPIRY_DAYS:
        status = "expiring"
    elif qty <= 0:
        status = "out"
    elif reorder and qty <= reorder:
        status = "low"
    sup_id = (level.supplier_id if level and level.supplier_id else "") or (live[-1].supplier_id if live else "") or (bs[-1].supplier_id if bs else "")
    if status in ("expiring", "expired"):
        step = {"kind": "return", "label": "Return", "batch": soonest.id} if soonest.supplier_id else {"kind": "sell", "label": "Sell first"}
    elif status in ("out", "low"):
        want = max(reorder * 2 - qty, int(math.ceil(per_day * 21)) - qty, reorder or 10)
        step = {"kind": "reorder", "label": f"Reorder {want}", "qty": want}
    mrp = (soonest.mrp if soonest else (live[0].mrp if live else 0)) or (item.mrp if item else 0) or (cat.mrp if cat else 0)
    return {
        "sku": sku, "name": name, "salt": cat.salt if cat else "", "form": cat.form if cat else "",
        "schedule": (cat.schedule if cat else "") or ("H" if cat and cat.rx else ""),
        "qty": int(qty), "reorder": reorder, "mrp": _r2(mrp), "status": status, "step": step,
        "daysLeft": days if soonest else None, "perDay": _r2(per_day),
        "supplier": sup_names.get(sup_id, ""), "supplierId": sup_id,
        "batches": [{"id": b.id, "batch": b.batch, "exp": b.exp, "qty": b.qty, "mrp": _r2(b.mrp), "days": _days_left(b.exp)} for b in live],
        "noBatch": not bs,
    }


def _stock_rows(db: Session, s: Store) -> list[dict]:
    items = {i.sku: i for i in db.scalars(select(StoreItem).where(StoreItem.store_id == s.id)).all()}
    bs = _batches(db, s.id)
    by: dict[str, list[StockBatch]] = {}
    names: dict[str, str] = {}
    for b in bs:
        by.setdefault(b.sku, []).append(b)
        names[b.sku] = b.name
    for sku, i in items.items():
        names.setdefault(sku, i.name)
    levels = {l.sku: l for l in db.scalars(select(StockLevel).where(StockLevel.store_id == s.id)).all()}
    cat = _catalog(db, names.keys())
    sold = _velocity(db, s.id, 30)
    sups = {x.id: x.name for x in db.scalars(select(Supplier).where(Supplier.store_id == s.id)).all()}
    return [_item_row(db, s, sku, names[sku], cat.get(sku), by.get(sku, []), items.get(sku), levels.get(sku),
                      sold.get(sku, 0), sups) for sku in names]


# ------------------------------------------------------------------------------------------------ counter
@r.get("/search")
def search(q: str = "", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Medicines this shop stocks, by brand or salt, each with the batch that would be sold next."""
    s = _shop(db, u)
    q = (q or "").strip().lower()
    rows = _stock_rows(db, s)
    if q:
        rows = [x for x in rows if q in x["name"].lower() or q in (x["salt"] or "").lower() or q == x["sku"].lower()]
    rows.sort(key=lambda x: (0 if x["name"].lower().startswith(q) else 1, x["qty"] <= 0, x["name"].lower()))
    return {"items": rows[:12]}


@r.get("/catalog")
def counter_catalog(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """The whole shelf in one go, kept on the counter device so billing works when the internet drops."""
    s = _shop(db, u)
    return {"items": _stock_rows(db, s), "store": {"name": s.name, "gstin": s.gstin, "licence": s.licence,
            "discount": s.discount_pct or 0}, "t": int(time.time())}


class PhoneLookupIn(BaseModel):
    phone: str = Field("", max_length=20)


# POST, not GET (13 Dec 2026): a phone number in a web address ends up in access logs and browser history.
@r.post("/customer")
def customer(body: PhoneLookupIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Whether this number has the app, so the bill can be offered to them. No name is shown: the customer is
    standing at the counter and says who they are; the shop does not look people up."""
    _shop(db, u)
    p = _phone10(body.phone)
    if not p:
        return {"app": False}
    hit = db.scalar(select(User).where(User.phone_ix == phone_key(p)))
    return {"app": bool(hit and hit.household_id)}


class LineIn(BaseModel):
    sku: str
    qty: int = Field(ge=1, le=999)


class RxIn(BaseModel):
    seen: bool = False
    patient: str = ""
    address: str = ""
    doctor: str = ""
    reg: str = ""


class BillIn(BaseModel):
    lines: list[LineIn]
    discount: float = Field(0, ge=0, le=100)
    pay: str = "cash"
    phone: str = ""
    sendToApp: bool = False
    rx: RxIn | None = None
    offlineId: str = ""
    madeAt: int = 0          # when the bill was made on the counter device, for bills sent after a dropped connection


def bill_json(b: CounterBill) -> dict:
    rx = b.rx or {}
    return {"id": b.id, "no": b.no, "t": b.t, "lines": b.lines, "mrpTotal": b.mrp_total, "discount": b.discount,
            "taxable": b.taxable, "tax": b.tax, "total": b.total, "roundOff": _r2(b.total - (b.mrp_total - b.discount)),
            "pay": b.pay, "phone": ("•••••" + b.phone[-4:]) if b.phone else "", "sentToApp": bool(b.household_id),
            "rx": {"seen": bool(rx.get("seen")), "patient": rx.get("patient", ""), "doctor": rx.get("doctor", ""),
                   "reg": rx.get("reg", ""), "address": rx.get("address", "")}, "cancelled": b.cancelled}


def _taxes(lines: list[dict], disc_pct: float) -> tuple[float, float, float, float, dict]:
    mrp_total = sum(ln["mrp"] * ln["qty"] for ln in lines)
    discount = _r2(mrp_total * disc_pct / 100)
    taxable = tax = 0.0
    by_rate: dict[str, dict] = {}
    for ln in lines:
        gross = ln["mrp"] * ln["qty"]
        net = gross - gross * disc_pct / 100
        tx = net - net / (1 + ln["gst"] / 100)
        taxable += net - tx
        tax += tx
        k = str(ln["gst"])
        by_rate.setdefault(k, {"taxable": 0.0, "tax": 0.0})
        by_rate[k]["taxable"] += net - tx
        by_rate[k]["tax"] += tx
    return _r2(mrp_total), discount, _r2(taxable), _r2(tax), by_rate


@r.post("/bills")
def make_bill(body: BillIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _shop(db, u)
    if body.offlineId:
        dup = db.scalar(select(CounterBill).where(CounterBill.store_id == s.id, CounterBill.offline_id == body.offlineId))
        if dup:
            return {"bill": bill_json(dup), "duplicate": True}
    if not body.lines:
        raise HTTPException(400, "Add a medicine first.")
    cap = OWNER_DISCOUNT if u.role in MONEY_ROLES else STAFF_DISCOUNT
    if body.discount > cap:
        raise HTTPException(403, f"Discounts above {cap}% need the owner.")
    if body.pay not in ("cash", "upi", "card"):
        raise HTTPException(400, "Choose UPI, cash or card.")
    offline = bool(body.offlineId and body.madeAt)
    skus = [ln.sku for ln in body.lines]
    cat = _catalog(db, skus)
    items = {i.sku: i for i in db.scalars(select(StoreItem).where(StoreItem.store_id == s.id, StoreItem.sku.in_(skus))).all()}
    bs = _batches(db, s.id, skus)
    out_lines, needs_rx, h1 = [], False, False
    for ln in body.lines:
        c, it = cat.get(ln.sku), items.get(ln.sku)
        sched = (c.schedule if c else "") or ("H" if c and c.rx else "")
        if sched == "X":
            raise HTTPException(400, f"{(c.name if c else ln.sku)} is Schedule X. It needs the separate Schedule X register, not a counter bill.")
        needs_rx = needs_rx or sched in ("H", "H1")
        h1 = h1 or sched == "H1"
        mine = [b for b in bs if b.sku == ln.sku and b.qty > 0 and _days_left(b.exp) >= 0]
        have = sum(b.qty for b in mine) if any(b.sku == ln.sku for b in bs) else int(it.stock if it else 0)
        name = (mine[0].name if mine else (it.name if it else (c.name if c else ln.sku)))
        if have < ln.qty and not offline:
            raise HTTPException(409, f"Only {have} of {name} in stock.")
        left, took = ln.qty, []
        for b in mine:
            if left <= 0:
                break
            k = min(left, b.qty)
            b.qty -= k
            left -= k
            took.append({"id": b.id, "batch": b.batch, "exp": b.exp, "qty": k})
        if not any(b.sku == ln.sku for b in bs) and it:
            it.stock = max(0, it.stock - ln.qty)
        mrp = (mine[0].mrp if mine else 0) or (it.mrp if it else 0) or (c.mrp if c else 0)
        gst = (mine[0].gst if mine else (s.gst_pct or 5)) or 5
        out_lines.append({"sku": ln.sku, "name": name, "qty": ln.qty, "mrp": _r2(mrp), "gst": gst, "schedule": sched,
                          "batches": took, "short": max(0, left)})
    rx = body.rx or RxIn()
    if needs_rx and not rx.seen and not offline:
        raise HTTPException(400, "This bill has a prescription medicine. Tick that the pharmacist has seen the prescription.")
    mrp_total, discount, taxable, tax, _ = _taxes(out_lines, body.discount)
    total = int(round(mrp_total - discount))
    no = (db.scalar(select(func.max(CounterBill.no)).where(CounterBill.store_id == s.id)) or 0) + 1
    b = CounterBill(store_id=s.id, no=no, offline_id=body.offlineId[:40], lines=out_lines, mrp_total=mrp_total,
                    discount=discount, total=total, tax=tax, taxable=taxable, pay=body.pay,
                    phone=_phone10(body.phone), by=u.id,
                    rx={"seen": rx.seen, "patient": rx.patient.strip()[:80], "address": rx.address.strip()[:160],
                        "doctor": rx.doctor.strip()[:80], "reg": rx.reg.strip()[:40], "h1": h1} if (needs_rx or rx.patient) else None)
    if offline and 0 < body.madeAt <= time.time() + 300:
        b.t = int(body.madeAt)
    db.add(b)
    for sku in skus:
        if any(x.sku == sku for x in bs):
            _sync_item(db, s, sku)
    sent = False
    if body.sendToApp and b.phone:
        hit = db.scalar(select(User).where(User.phone_ix == phone_key(b.phone)))
        if hit and hit.household_id:
            from .inbox import notify
            names = ", ".join(f"{ln['name']} × {ln['qty']}" for ln in out_lines)[:240]
            notify(db, hit.household_id, "bill", f"Your bill from {s.name} · ₹{total}", names,
                   ref={"bill": b.id, "store": s.id, "skus": skus}, url="/app#medicines")
            b.household_id = hit.household_id
            sent = True
    from .activity import act
    act(db, u, "bill", f"Bill {b.no} · {len(out_lines)} item{'s' if len(out_lines) != 1 else ''} · {b.pay.upper()}" + (" · prescription seen" if (b.rx or {}).get('seen') else ""), b.id, b.total)
    if b.discount and b.mrp_total and b.discount / b.mrp_total > 0.0501:
        act(db, u, "discount", f"Bill {b.no} · {round(b.discount / b.mrp_total * 100)}% off · ₹{round(b.discount)}", b.id, b.discount)
    db.flush()
    return {"bill": bill_json(b), "sent": sent}


@r.get("/bills")
def bills(day: str = "", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _shop(db, u)
    d = datetime.strptime(day, "%Y-%m-%d") if day else datetime.combine(date.today(), datetime.min.time())
    t0 = d.timestamp()
    rows = db.scalars(select(CounterBill).where(CounterBill.store_id == s.id, CounterBill.t >= t0, CounterBill.t < t0 + 86400)
                      .order_by(CounterBill.t.desc())).all()
    live = [b for b in rows if not b.cancelled]
    return {"bills": [bill_json(b) for b in rows], "count": len(live), "total": sum(b.total for b in live)}


class CancelIn(BaseModel):
    reason: str = Field("", max_length=120)


@r.post("/bills/{bid}/cancel")
def cancel_bill(bid: str, body: CancelIn | None = None, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """A cancelled bill puts its strips back on their own batches. It stays in the register, marked cancelled."""
    s = _shop(db, u)
    b = db.get(CounterBill, bid)
    if not b or b.store_id != s.id:
        raise HTTPException(404)
    if b.cancelled:
        return {"bill": bill_json(b)}
    if u.role not in MONEY_ROLES and time.time() - b.t > 3600:
        raise HTTPException(403, "Bills older than an hour are cancelled by the owner.")
    for ln in b.lines or []:
        for t in ln.get("batches") or []:
            x = db.get(StockBatch, t["id"])
            if x and x.store_id == s.id:
                x.qty += int(t["qty"])
        _sync_item(db, s, ln["sku"])
    from .activity import act
    why = " ".join(((body.reason if body else "") or "").split())[:120]
    act(db, u, "cancel", f"Cancelled bill {b.no} · strips back on the shelf" + (f" · {why}" if why else ""), b.id, b.total)
    b.cancelled = True
    return {"bill": bill_json(b)}


class RxFix(BaseModel):
    patient: str = ""
    address: str = ""
    doctor: str = ""
    reg: str = ""


@r.post("/bills/{bid}/rx")
def complete_rx(bid: str, body: RxFix, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Fill in what the H1 register still needs for a bill. Earlier values are kept in the history."""
    s = _shop(db, u)
    b = db.get(CounterBill, bid)
    if not b or b.store_id != s.id:
        raise HTTPException(404)
    rx = dict(b.rx or {})
    hist = list(rx.get("history") or [])
    hist.append({k: rx.get(k, "") for k in ("patient", "address", "doctor", "reg")} | {"by": u.id, "t": int(time.time())})
    for k in ("patient", "address", "doctor", "reg"):
        v = getattr(body, k).strip()
        if v:
            rx[k] = v[:160]
    rx["history"] = hist[-10:]
    b.rx = rx
    return {"bill": bill_json(b)}


# ------------------------------------------------------------------------------------------------ stock
@r.get("/stock")
def stock(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _shop(db, u)
    rows = _stock_rows(db, s)
    bs = [b for b in _batches(db, s.id) if b.qty > 0]
    expiring = [b for b in bs if _days_left(b.exp) <= EXPIRY_DAYS]
    kpi = {"expiring": len({b.sku for b in expiring}),
           "expiringValue": _r2(sum(b.qty * b.cost for b in expiring)),
           "low": sum(1 for x in rows if x["status"] == "low"),
           "out": sum(1 for x in rows if x["status"] == "out"),
           "value": _r2(sum(b.qty * b.cost for b in bs)) if u.role in MONEY_ROLES else None,
           "count": len(rows)}
    order = {"expired": 0, "expiring": 1, "out": 2, "low": 3, "ok": 4}
    rows.sort(key=lambda x: (order[x["status"]], x["daysLeft"] if x["daysLeft"] is not None else 9999, x["name"].lower()))
    # One suggestion, only when it is worth money: batches whose supplier still takes them back.
    sup = {x.id: x for x in db.scalars(select(Supplier).where(Supplier.store_id == s.id)).all()}
    ret: dict[str, list[StockBatch]] = {}
    for b in expiring:
        sp = sup.get(b.supplier_id)
        if sp and _days_left(b.exp) >= (sp.return_days or 0):
            ret.setdefault(sp.id, []).append(b)
    tip = None
    if ret:
        sid, lst = max(ret.items(), key=lambda kv: sum(b.qty * b.cost for b in kv[1]))
        sp = sup[sid]
        credit = sum(b.qty * b.cost * (1 + b.gst / 100) for b in lst)
        close = min(_days_left(b.exp) - (sp.return_days or 0) for b in lst)
        tip = {"supplier": sp.name, "supplierId": sid, "batches": [b.id for b in lst], "n": len(lst),
               "credit": int(round(credit)), "daysToClose": max(0, close)}
    return {"items": rows, "kpi": kpi, "tip": tip}


class LevelIn(BaseModel):
    reorder: int = Field(ge=0, le=100000)
    supplierId: str = ""


@r.put("/stock/{sku}/level")
def set_level(sku: str, body: LevelIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _shop(db, u)
    lv = db.get(StockLevel, (s.id, sku)) or StockLevel(store_id=s.id, sku=sku)
    lv.reorder = body.reorder
    if body.supplierId:
        lv.supplier_id = body.supplierId
    db.merge(lv)
    from .activity import act
    act(db, u, "stock", f"Reorder level for {sku} set to {body.reorder}", sku)
    return {"ok": True}



def order_take(db: Session, s: Store, lines: list[dict]) -> None:
    """An app order takes the same shelf as the counter: oldest expiry first, batch noted on the line for the pharmacist.
    (The app already took StoreItem.stock; for medicines kept in batches that number is resynced from the batches.)"""
    for ln in lines:
        rows = [b for b in _batches(db, s.id, [ln.get("sku")]) if b.qty > 0]
        if not rows:
            continue
        left, took = int(ln.get("qty") or 0), []
        for b in rows:
            if not left:
                break
            n = min(left, b.qty)
            b.qty -= n
            left -= n
            took.append({"id": b.id, "batch": b.batch, "exp": b.exp, "qty": n})
        ln["batches"] = took
        db.flush()
        _sync_item(db, s, ln["sku"])


def order_return(db: Session, o) -> None:
    """A cancelled app order puts its medicines back on the shelf, into the batches they came from, once."""
    if not o or o.kind != "medicine" or any(t.get("s") == "restocked" for t in (o.timeline or [])):
        return
    s = db.get(Store, o.store_id)
    if not s:
        return
    for ln in (o.items or []):
        if ln.get("batches"):
            for t in ln["batches"]:
                b = db.get(StockBatch, t["id"])
                if b and b.store_id == s.id:
                    b.qty += int(t["qty"])
            db.flush()
            _sync_item(db, s, ln["sku"])
        else:
            it = db.scalar(select(StoreItem).where(StoreItem.store_id == s.id, StoreItem.sku == ln.get("sku")))
            if it:
                it.stock += int(ln.get("qty") or 0)
    o.timeline = (o.timeline or []) + [{"s": "restocked", "t": now()}]


class CountLine(BaseModel):
    sku: str
    counted: int = Field(ge=0, le=100000)


class CountIn(BaseModel):
    lines: list[CountLine] = Field(min_length=1, max_length=2000)


@r.post("/count")
def count_stock(body: CountIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """A shelf count. A shortfall comes off the oldest-expiry batches first (as it would have been sold); extra strips
    go onto the newest batch. Every difference is valued at cost and written to Activity."""
    s = _shop(db, u)
    if u.role not in MONEY_ROLES and u.role != "pharmacist":
        raise HTTPException(403, "The owner, a manager or the pharmacist counts stock.")
    out = []
    for ln in body.lines:
        rows = _batches(db, s.id, [ln.sku])
        if not rows:
            continue
        live = [b for b in rows if b.qty > 0]
        system = sum(b.qty for b in live)
        diff = ln.counted - system
        if not diff:
            continue
        cost = 0.0
        if diff < 0:
            left = -diff
            for b in live:
                if not left:
                    break
                n = min(left, b.qty)
                b.qty -= n
                left -= n
                cost += n * (b.cost or 0)
        else:
            nb = max(rows, key=lambda b: (b.exp or "", b.id))
            nb.qty += diff
            cost = diff * (nb.cost or 0)
        db.flush()
        _sync_item(db, s, ln.sku)
        out.append({"sku": ln.sku, "name": rows[0].name, "system": system, "counted": ln.counted, "diff": diff, "value": _r2(cost)})
    short = _r2(sum(x["value"] for x in out if x["diff"] < 0))
    extra = _r2(sum(x["value"] for x in out if x["diff"] > 0))
    from .activity import act
    for x in out:
        act(db, u, "stock", f"Count · {x['name']} · shelf {x['counted']}, system {x['system']} ({'+' if x['diff'] > 0 else ''}{x['diff']})", x["sku"], x["value"])
    act(db, u, "stock", f"Stock count saved · {len(body.lines)} counted · {len(out)} differences", "", short)
    return {"lines": out, "counted": len(body.lines), "short": short, "extra": extra}


class MoveIn(BaseModel):
    to: str
    sku: str
    qty: int = Field(gt=0, le=10000)


@r.post("/transfer")
def transfer(body: MoveIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """The owner moves strips to another of their shops: oldest expiry first, batch and expiry go with them."""
    s = _shop(db, u)
    if u.role != "owner":
        raise HTTPException(403, "Only the owner moves stock between branches.")
    to = db.get(Store, body.to)
    own = (s.owner_email or "").strip().lower()
    if not to or to.id == s.id or to.kind != "pharmacy" or not own or (to.owner_email or "").strip().lower() != own:
        raise HTTPException(404, "That branch isn't one of your shops.")
    rows = db.scalars(select(StockBatch).where(StockBatch.store_id == s.id, StockBatch.sku == body.sku, StockBatch.qty > 0)
                      .order_by(StockBatch.exp, StockBatch.id)).all()
    have = sum(b.qty for b in rows)
    if have < body.qty:
        raise HTTPException(400, f"Only {have} on the shelf here.")
    left, lines, name = body.qty, [], rows[0].name if rows else ""
    for b in rows:
        if not left:
            break
        n = min(left, b.qty)
        b.qty -= n
        left -= n
        db.add(StockBatch(store_id=to.id, sku=b.sku, name=b.name, batch=b.batch, exp=b.exp, qty=n, mrp=b.mrp, cost=b.cost, gst=b.gst,
                          supplier_id=b.supplier_id, purchase_id=b.purchase_id))
        lines.append({"batch": b.batch, "exp": b.exp, "qty": n})
    db.flush()
    _sync_item(db, s, body.sku, name, rows[0].mrp)
    _sync_item(db, to, body.sku, name, rows[0].mrp)
    from .activity import act
    act(db, u, "stock", f"Moved {body.qty} of {name} to {to.name}", body.sku)
    return {"moved": body.qty, "to": to.name, "lines": lines}


class ReturnIn(BaseModel):
    batches: list[int]


@r.post("/returns")
def make_return(body: ReturnIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Strips going back to the supplier come off the shelf now; the credit note is what the supplier owes."""
    s = _shop(db, u)
    lines, credit = [], 0.0
    for bid in body.batches[:200]:
        b = db.get(StockBatch, bid)
        if not b or b.store_id != s.id or b.qty <= 0:
            continue
        c = b.qty * b.cost * (1 + b.gst / 100)
        credit += c
        lines.append({"name": b.name, "batch": b.batch, "exp": b.exp, "qty": b.qty, "value": _r2(c)})
        b.returned += b.qty
        b.qty = 0
        _sync_item(db, s, b.sku)
    if not lines:
        raise HTTPException(400, "Nothing left to return in those batches.")
    from .activity import act
    act(db, u, "stock", f"Return list made · {len(lines)} batch{'es' if len(lines) != 1 else ''} · ₹{_r2(credit)} credit", "", credit)
    return {"lines": lines, "credit": _r2(credit)}


# ------------------------------------------------------------------------------------------------ purchases
class PLine(BaseModel):
    sku: str = ""
    name: str
    batch: str = ""
    exp: str = ""
    qty: int = Field(0, ge=0, le=100000)
    free: int = Field(0, ge=0, le=100000)
    rate: float = Field(0, ge=0)
    mrp: float = Field(0, ge=0)
    gst: float = Field(5, ge=0, le=28)
    check: str = ""


class PurchaseIn(BaseModel):
    supplier: str
    supplierGstin: str = ""
    invoiceNo: str = ""
    date: str = ""
    dueDays: int = Field(30, ge=0, le=180)
    returnDays: int = Field(0, ge=0, le=365)
    lines: list[PLine]
    add: bool = False
    photo: str = ""
    id: str = ""


def _pjson(p: Purchase, sup: Supplier | None) -> dict:
    return {"id": p.id, "supplier": sup.name if sup else "", "supplierId": p.supplier_id, "invoiceNo": p.invoice_no,
            "date": p.date, "due": p.due, "lines": p.lines, "taxable": p.taxable, "tax": p.tax, "total": p.total,
            "paid": p.paid, "owed": _r2(p.total - p.paid) if p.status == "added" else 0, "status": p.status,
            "strips": sum(int(x.get("qty") or 0) + int(x.get("free") or 0) for x in p.lines or [])}


def _norm_exp(e: str) -> str:
    e = (e or "").strip().replace(" ", "")
    for fmt in ("%Y-%m", "%m/%Y", "%m/%y", "%m-%Y", "%m-%y", "%b%Y", "%b-%Y", "%b%y"):
        try:
            return datetime.strptime(e, fmt).strftime("%Y-%m")
        except ValueError:
            pass
    return ""


@r.post("/purchases")
def save_purchase(body: PurchaseIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _shop(db, u)
    name = body.supplier.strip()
    if not name:
        raise HTTPException(400, "Who is the supplier?")
    lines = [ln for ln in body.lines if ln.name.strip() and (ln.qty or ln.free)]
    if not lines:
        raise HTTPException(400, "Add at least one medicine.")
    sup = db.scalar(select(Supplier).where(Supplier.store_id == s.id, func.lower(Supplier.name) == name.lower()))
    if not sup:
        sup = Supplier(store_id=s.id, name=name[:120])
        db.add(sup)
        db.flush()
    if body.supplierGstin:
        sup.gstin = body.supplierGstin.strip()[:20]
    if body.returnDays:
        sup.return_days = body.returnDays
    d = body.date or date.today().isoformat()
    try:
        due = (date.fromisoformat(d) + timedelta(days=body.dueDays)).isoformat()
    except ValueError:
        raise HTTPException(400, "Invoice date: use YYYY-MM-DD.")
    cat_by_name = {c.name.lower(): c for c in db.scalars(select(CatalogMed)).all()} if any(not ln.sku for ln in lines) else {}
    out, taxable, tax = [], 0.0, 0.0
    for ln in lines:
        sku = ln.sku or (cat_by_name.get(ln.name.strip().lower()).sku if cat_by_name.get(ln.name.strip().lower()) else "")
        if not sku:
            sku = "x-" + "".join(ch for ch in ln.name.lower() if ch.isalnum())[:30]
        exp = _norm_exp(ln.exp)
        if body.add and not exp:
            raise HTTPException(400, f"{ln.name}: expiry month is missing.")
        if body.add and ln.check:
            raise HTTPException(400, f"{ln.name}: please check the highlighted value first.")
        amt = ln.qty * ln.rate
        taxable += amt
        tax += amt * ln.gst / 100
        out.append({"sku": sku, "name": ln.name.strip()[:120], "batch": ln.batch.strip()[:40], "exp": exp or ln.exp,
                    "qty": ln.qty, "free": ln.free, "rate": _r2(ln.rate), "mrp": _r2(ln.mrp), "gst": ln.gst,
                    "amount": _r2(amt), "check": ln.check})
    p = db.get(Purchase, body.id) if body.id else None
    if p and (p.store_id != s.id or p.status != "draft"):
        raise HTTPException(409, "This invoice is already in stock.")
    if not p:
        p = Purchase(store_id=s.id, by=u.id)
        db.add(p)
    p.supplier_id, p.invoice_no, p.date, p.due, p.lines = sup.id, body.invoiceNo.strip()[:40], d, due, out
    p.taxable, p.tax, p.total, p.photo = _r2(taxable), _r2(tax), float(round(taxable + tax)), body.photo[:64] or p.photo
    db.flush()
    if body.add:
        _add_to_stock(db, s, p, sup)
        from .activity import act
        act(db, u, "purchase", f"Added invoice {p.invoice_no} from {sup.name} to stock · {len(out)} lines", p.id, p.total)
    return {"purchase": _pjson(p, sup)}


def _add_to_stock(db: Session, s: Store, p: Purchase, sup: Supplier) -> None:
    for ln in p.lines:
        q = int(ln["qty"]) + int(ln.get("free") or 0)
        if q <= 0:
            continue
        # Free strips share the batch; the cost per strip is what was paid spread over every strip received.
        cost = (ln["qty"] * ln["rate"]) / q if q else 0
        db.add(StockBatch(store_id=s.id, sku=ln["sku"], name=ln["name"], batch=ln["batch"], exp=ln["exp"], qty=q,
                          mrp=ln["mrp"], cost=_r2(cost), gst=ln["gst"], supplier_id=sup.id, purchase_id=p.id))
        db.flush()
        _sync_item(db, s, ln["sku"], ln["name"], ln["mrp"])
        lv = db.get(StockLevel, (s.id, ln["sku"]))
        if not lv:
            db.add(StockLevel(store_id=s.id, sku=ln["sku"], reorder=0, supplier_id=sup.id))
    p.status = "added"


@r.post("/purchases/{pid}/add")
def add_purchase(pid: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _shop(db, u)
    p = db.get(Purchase, pid)
    if not p or p.store_id != s.id:
        raise HTTPException(404)
    if p.status == "added":
        raise HTTPException(409, "Already added to stock.")
    bad = [ln["name"] for ln in p.lines if ln.get("check") or not _norm_exp(ln.get("exp", ""))]
    if bad:
        raise HTTPException(400, f"Check {bad[0]} first.")
    _add_to_stock(db, s, p, db.get(Supplier, p.supplier_id))
    from .activity import act
    act(db, u, "purchase", f"Added invoice {p.invoice_no or ''} to stock · {len(p.lines or [])} lines", p.id, p.total)
    return {"purchase": _pjson(p, db.get(Supplier, p.supplier_id))}


@r.get("/purchases")
def purchases(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _shop(db, u)
    sups = {x.id: x for x in db.scalars(select(Supplier).where(Supplier.store_id == s.id)).all()}
    rows = db.scalars(select(Purchase).where(Purchase.store_id == s.id).order_by(Purchase.t.desc()).limit(60)).all()
    owed: dict[str, dict] = {}
    for p in rows:
        if p.status == "added" and p.total - p.paid > 0.5:
            o = owed.setdefault(p.supplier_id, {"supplier": sups[p.supplier_id].name if p.supplier_id in sups else "", "owed": 0.0, "nextDue": ""})
            o["owed"] = _r2(o["owed"] + p.total - p.paid)
            if not o["nextDue"] or p.due < o["nextDue"]:
                o["nextDue"] = p.due
    show_money = u.role in MONEY_ROLES
    return {"purchases": [_pjson(p, sups.get(p.supplier_id)) for p in rows],
            "suppliers": [{"id": x.id, "name": x.name, "gstin": x.gstin, "returnDays": x.return_days} for x in sups.values()],
            "owed": list(owed.values()) if show_money else []}


class PaidIn(BaseModel):
    amount: float = Field(gt=0)


@r.post("/purchases/{pid}/paid")
def purchase_paid(pid: str, body: PaidIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _shop(db, u)
    _money(u)
    p = db.get(Purchase, pid)
    if not p or p.store_id != s.id:
        raise HTTPException(404)
    p.paid = _r2(min(p.total, p.paid + body.amount))
    from .activity import act
    act(db, u, "purchase", f"Marked invoice {p.invoice_no or ''} paid", p.id, p.total)
    return {"purchase": _pjson(p, db.get(Supplier, p.supplier_id))}


INVOICE_SYSTEM = """You read a pharmacy distributor's purchase invoice from India. Return JSON only:
{"supplier":"", "supplierGstin":"", "invoiceNo":"", "date":"YYYY-MM-DD", "dueDays":30,
 "lines":[{"name":"brand and strength as printed","batch":"","exp":"MM/YYYY","qty":0,"free":0,"rate":0,"mrp":0,"gst":5,
 "unsure":["exp"|"batch"|"qty"|"rate"|"mrp"]}], "total":0}
qty is billed strips, free is free strips (scheme), rate is the purchase rate per strip before GST, mrp per strip.
List a field under "unsure" when you cannot read it clearly. Never guess a batch or expiry: leave it "" and mark it unsure."""


@r.post("/purchases/read")
async def read_invoice(file: UploadFile = File(...), db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Read a supplier invoice photo into lines the shop checks before anything is added."""
    s = _shop(db, u)
    from . import ai
    data = await file.read()
    if not data or len(data) > 12 * 1024 * 1024:
        raise HTTPException(400, "Choose a photo under 12 MB.")
    if not ai.available():
        raise HTTPException(503, "Reading invoices is not available right now. Type the lines in instead.")
    import base64
    mime = file.content_type or "image/jpeg"
    src = ({"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": base64.b64encode(data).decode()}}
           if data[:4] == b"%PDF" else
           {"type": "image", "source": {"type": "base64", "media_type": mime, "data": base64.b64encode(data).decode()}})
    try:
        res = ai.create(max_tokens=3000, system=INVOICE_SYSTEM,
                        messages=[{"role": "user", "content": [src, {"type": "text", "text": "Read this invoice and return the JSON now."}]}])
        raw = "".join(b.text for b in res.content if getattr(b, "type", "") == "text")
        out = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
    except Exception as e:  # noqa: BLE001
        print(f"[desk] invoice read failed: {type(e).__name__}: {str(e)[:160]}", flush=True)
        raise HTTPException(502, "Couldn't read this photo. Try a sharper photo, or type the lines in.")
    cat = {c.name.lower(): c.sku for c in db.scalars(select(CatalogMed)).all()}
    lines = []
    for ln in (out.get("lines") or [])[:80]:
        nm = str(ln.get("name") or "").strip()
        if not nm:
            continue
        unsure = [x for x in (ln.get("unsure") or []) if x in ("exp", "batch", "qty", "rate", "mrp")]
        exp = _norm_exp(str(ln.get("exp") or ""))
        if not exp and "exp" not in unsure:
            unsure.append("exp")
        lines.append({"sku": cat.get(nm.lower(), ""), "name": nm[:120], "batch": str(ln.get("batch") or "")[:40],
                      "exp": exp, "qty": int(ln.get("qty") or 0), "free": int(ln.get("free") or 0),
                      "rate": float(ln.get("rate") or 0), "mrp": float(ln.get("mrp") or 0),
                      "gst": float(ln.get("gst") or 5), "check": unsure[0] if unsure else ""})
    taxable = sum(x["qty"] * x["rate"] for x in lines)
    tax = sum(x["qty"] * x["rate"] * x["gst"] / 100 for x in lines)
    printed = float(out.get("total") or 0)
    return {"supplier": str(out.get("supplier") or "")[:120], "supplierGstin": str(out.get("supplierGstin") or "")[:20],
            "invoiceNo": str(out.get("invoiceNo") or "")[:40], "date": str(out.get("date") or "")[:10],
            "dueDays": int(out.get("dueDays") or 30), "lines": lines,
            "matches": bool(printed) and abs(printed - (taxable + tax)) <= 2, "printedTotal": printed}


# ------------------------------------------------------------------------------------------------ records
def _month_range(month: str) -> tuple[float, float]:
    m = month or _month_now()
    y, mo = int(m[:4]), int(m[5:7])
    a = datetime(y, mo, 1)
    b = datetime(y + (mo // 12), mo % 12 + 1, 1)
    return a.timestamp(), b.timestamp()


@r.get("/h1")
def h1_register(month: str = "", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """The Schedule H1 register, built from each bill that sold an H1 medicine. Cancelled bills stay, marked."""
    s = _shop(db, u)
    a, b = _month_range(month)
    rows = db.scalars(select(CounterBill).where(CounterBill.store_id == s.id, CounterBill.t >= a, CounterBill.t < b)
                      .order_by(CounterBill.t.desc())).all()
    out = []
    for bl in rows:
        rx = bl.rx or {}
        for ln in bl.lines or []:
            if ln.get("schedule") != "H1":
                continue
            missing = [k for k, lab in (("patient", "patient"), ("doctor", "doctor")) if not (rx.get(k) or "").strip()]
            out.append({"bill": bl.id, "no": bl.no, "t": bl.t, "name": ln["name"], "qty": ln["qty"],
                        "batches": ", ".join(x["batch"] for x in ln.get("batches") or [] if x.get("batch")),
                        "patient": rx.get("patient", ""), "address": rx.get("address", ""), "doctor": rx.get("doctor", ""),
                        "reg": rx.get("reg", ""), "missing": missing, "cancelled": bl.cancelled, "rxKind": "Paper · seen at the counter" if rx.get("seen") else ""})
    # app orders that sold an H1 medicine: the pharmacist's check names the prescriber; a digital prescription is signed
    from .carelink import erx_json
    orders = db.scalars(select(Order).where(Order.store_id == s.id, Order.kind == "medicine", Order.created >= a, Order.created < b)).all()
    skus = {i.get("sku") for o in orders for i in (o.items or [])}
    sch = {c.sku: c.schedule for c in db.scalars(select(CatalogMed).where(CatalogMed.sku.in_(list(skus)))).all()} if skus else {}
    for o in orders:
        e = erx_json(db, o) if o.rx_shared else None
        for ln in o.items or []:
            if sch.get(ln.get("sku")) != "H1":
                continue
            doc, reg = (o.rx_doctor or (e or {}).get("doctor", "")), (o.rx_reg_no or (e or {}).get("regNo", ""))
            missing = [k for k, v in (("patient", o.member), ("doctor", doc)) if not (v or "").strip()]
            out.append({"bill": o.id, "no": o.id, "t": o.created, "name": ln.get("name"), "qty": ln.get("qty", 1),
                        "batches": ", ".join(x["batch"] for x in ln.get("batches") or [] if x.get("batch")), "patient": o.member or "",
                        "address": o.address or "", "doctor": doc, "reg": reg, "missing": missing, "cancelled": o.status == "cancelled",
                        "rxKind": "Digital · signed" if e else "Paper · photo kept", "app": True})
    out.sort(key=lambda x: -x["t"])
    return {"month": month or _month_now(), "entries": out, "gaps": sum(1 for x in out if x["missing"] and not x["cancelled"])}


def _gst(db: Session, s: Store, month: str) -> dict:
    a, b = _month_range(month)
    bills = db.scalars(select(CounterBill).where(CounterBill.store_id == s.id, CounterBill.cancelled.is_(False),
                                                 CounterBill.t >= a, CounterBill.t < b)).all()
    by: dict[str, dict] = {}
    for bl in bills:
        disc_pct = (bl.discount / bl.mrp_total * 100) if bl.mrp_total else 0
        _, _, _, _, br = _taxes(bl.lines or [], disc_pct)
        for k, v in br.items():
            x = by.setdefault(k, {"taxable": 0.0, "tax": 0.0})
            x["taxable"] += v["taxable"]
            x["tax"] += v["tax"]
    m = month or _month_now()
    pur = db.scalars(select(Purchase).where(Purchase.store_id == s.id, Purchase.status == "added", Purchase.date.like(f"{m}%"))).all()
    sales_taxable = sum(v["taxable"] for v in by.values())
    out_tax = sum(v["tax"] for v in by.values())
    in_tax = sum(p.tax for p in pur)
    y, mo = int(m[:4]), int(m[5:7])
    due = date(y + (mo // 12), mo % 12 + 1, 11).isoformat()
    return {"month": m, "bills": len(bills), "salesTaxable": _r2(sales_taxable), "outputTax": _r2(out_tax),
            "inputTax": _r2(in_tax), "payable": _r2(max(0.0, out_tax - in_tax)), "credit": _r2(max(0.0, in_tax - out_tax)),
            "byRate": [{"rate": float(k), "taxable": _r2(v["taxable"]), "cgst": _r2(v["tax"] / 2), "sgst": _r2(v["tax"] / 2)}
                       for k, v in sorted(by.items(), key=lambda kv: float(kv[0]))],
            "gstr1Due": due, "gstin": s.gstin}


@r.get("/gst")
def gst(month: str = "", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _shop(db, u)
    _money(u)
    return _gst(db, s, month)


@r.get("/gst/export")
def gst_export(month: str = "", fmt: str = "excel", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Every bill of the month, one line per GST rate, for the accountant (CSV opens in Excel; the Tally file is
    a plain sales-voucher import)."""
    s = _shop(db, u)
    _money(u)
    a, b = _month_range(month)
    m = month or _month_now()
    bills = db.scalars(select(CounterBill).where(CounterBill.store_id == s.id, CounterBill.cancelled.is_(False),
                                                 CounterBill.t >= a, CounterBill.t < b).order_by(CounterBill.no)).all()
    rows = []
    for bl in bills:
        disc_pct = (bl.discount / bl.mrp_total * 100) if bl.mrp_total else 0
        _, _, _, _, br = _taxes(bl.lines or [], disc_pct)
        d = datetime.fromtimestamp(bl.t).strftime("%Y-%m-%d")
        for k, v in sorted(br.items()):
            rows.append((d, bl.no, "3004", float(k), _r2(v["taxable"]), _r2(v["tax"] / 2), _r2(v["tax"] / 2), _r2(v["taxable"] + v["tax"]), bl.pay))
    if fmt == "tally":
        x = ["<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA><REQUESTDESC>"
             "<REPORTNAME>Vouchers</REPORTNAME></REQUESTDESC><REQUESTDATA>"]
        for d, no, _h, rate, tv, cg, sg, tot, pay in rows:
            dd = d.replace("-", "")
            x.append(f'<TALLYMESSAGE xmlns:UDF="TallyUDF"><VOUCHER VCHTYPE="Sales" ACTION="Create"><DATE>{dd}</DATE>'
                     f"<VOUCHERNUMBER>{no}</VOUCHERNUMBER><NARRATION>Counter bill {no} · GST {rate:g}%</NARRATION>"
                     f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{'Cash' if pay == 'cash' else 'Bank'}</LEDGERNAME><AMOUNT>-{tot:.2f}</AMOUNT></ALLLEDGERENTRIES.LIST>"
                     f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>Sales {rate:g}%</LEDGERNAME><AMOUNT>{tv:.2f}</AMOUNT></ALLLEDGERENTRIES.LIST>"
                     f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>Output CGST {rate / 2:g}%</LEDGERNAME><AMOUNT>{cg:.2f}</AMOUNT></ALLLEDGERENTRIES.LIST>"
                     f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>Output SGST {rate / 2:g}%</LEDGERNAME><AMOUNT>{sg:.2f}</AMOUNT></ALLLEDGERENTRIES.LIST>"
                     "</VOUCHER></TALLYMESSAGE>")
        x.append("</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>")
        return Response("".join(x), media_type="application/xml",
                        headers={"content-disposition": f'attachment; filename="sales-{m}-tally.xml"'})
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Bill no", "HSN", "GST %", "Taxable value", "CGST", "SGST", "Total", "Paid by"])
    w.writerows(rows)
    return Response("﻿" + buf.getvalue(), media_type="text/csv",
                    headers={"content-disposition": f'attachment; filename="sales-{m}.csv"'})


# ------------------------------------------------------------------------------------------------ brief
@r.get("/brief")
def brief(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """The owner's morning: a few things worth doing today, each with one action, from the shop's own numbers."""
    s = _shop(db, u)
    now_t = time.time()
    t0 = datetime.combine(date.today(), datetime.min.time()).timestamp()
    y0 = t0 - 86400

    def day_sales(a: float) -> tuple[int, int]:
        bl = db.scalars(select(CounterBill).where(CounterBill.store_id == s.id, CounterBill.cancelled.is_(False),
                                                  CounterBill.t >= a, CounterBill.t < a + 86400)).all()
        return sum(b.total for b in bl), len(bl)

    ys, yn = day_sales(y0)
    past = [day_sales(y0 - 7 * 86400 * k)[0] for k in range(1, 5)]
    usual = sum(past) / len([p for p in past if p]) if any(past) else 0
    app_y = db.scalars(select(Order).where(Order.store_id == s.id, Order.kind == "medicine", Order.created >= y0,
                                           Order.created < t0, Order.status.notin_(("cancelled", "refused")))).all()
    waiting = db.scalars(select(Order).where(Order.store_id == s.id, Order.status == "placed")).all()
    st = stock(db=db, u=u)
    last7 = _velocity(db, s.id, 7)
    prev = _velocity(db, s.id, 28, now_t - 7 * 86400)
    rows = {x["sku"]: x for x in st["items"]}
    demand = []
    for sku, n7 in last7.items():
        base = prev.get(sku, 0) / 4
        if n7 >= 6 and base > 0 and n7 >= 1.5 * base:
            x = rows.get(sku)
            qty = x["qty"] if x else 0
            per_day = n7 / 7
            demand.append({"sku": sku, "name": x["name"] if x else sku, "usual": int(round(base * 2)),
                           "expected": int(round(n7 * 2)), "qty": qty, "ratio": _r2(n7 / base),
                           "coverDays": int(qty / per_day) if per_day else None,
                           "suggest": max(0, int(math.ceil(per_day * 14)) - qty)})
    demand.sort(key=lambda d: -d["ratio"])
    things = []
    short = [d for d in demand if d["coverDays"] is not None and d["coverDays"] < 7]
    if short:
        names = " and ".join(d["name"] for d in short[:2])
        things.append({"kind": "demand", "title": f"{names} {'is' if len(short) == 1 else 'are'} selling {short[0]['ratio']:g}× faster",
                       "body": f"At this pace {'it runs' if len(short) == 1 else 'they run'} out in {short[0]['coverDays']} days.",
                       "action": {"label": "See what to order", "view": "stock"}, "ai": True})
    if st["tip"]:
        t = st["tip"]
        things.append({"kind": "return", "title": f"{t['supplier']} returns close in {t['daysToClose']} days",
                       "body": f"{t['n']} expiring batch{'es' if t['n'] != 1 else ''} · ₹{t['credit']:,} credit if returned in time.",
                       "action": {"label": "Make the return list", "view": "stock"}})
    if waiting:
        oldest = min(o.created for o in waiting)
        things.append({"kind": "orders", "title": f"{len(waiting)} app order{'s' if len(waiting) != 1 else ''} waiting",
                       "body": f"Oldest came in {max(1, int((now_t - oldest) / 60))} min ago. Patients see how fast you reply.",
                       "action": {"label": "Open orders", "view": "orders"}})
    if usual and ys < usual * 0.85:
        things.append({"kind": "sales", "title": f"Yesterday was {int(round((1 - ys / usual) * 100))}% below a usual {datetime.fromtimestamp(y0).strftime('%A')}",
                       "body": f"₹{ys:,} against about ₹{int(usual):,}.", "action": {"label": "See yesterday's bills", "view": "counter"}})
    if st["kpi"]["out"]:
        things.append({"kind": "out", "title": f"{st['kpi']['out']} medicine{'s' if st['kpi']['out'] != 1 else ''} out of stock",
                       "body": "Families who search for them on the app see another shop.", "action": {"label": "Reorder", "view": "stock"}})
    money = u.role in MONEY_ROLES
    # an owner of several branches: yesterday at each, and a branch well below its usual day
    branches = []
    own = (s.owner_email or "").strip().lower()
    if u.role == "owner" and own:
        for b in db.scalars(select(Store).where(Store.owner_ix == email_key(own), Store.kind == "pharmacy").order_by(Store.name)).all():
            def bsales(a: float, sid: str = b.id) -> tuple[int, int]:
                bl = db.scalars(select(CounterBill).where(CounterBill.store_id == sid, CounterBill.cancelled.is_(False), CounterBill.t >= a, CounterBill.t < a + 86400)).all()
                return sum(x.total for x in bl), len(bl)
            by, bn = bsales(y0)
            bp = [bsales(y0 - 7 * 86400 * k)[0] for k in range(1, 5)]
            bu = sum(bp) / len([x for x in bp if x]) if any(bp) else 0
            branches.append({"id": b.id, "name": b.name, "area": b.area or b.city, "here": b.id == s.id, "salesY": by, "billsY": bn, "usual": int(bu),
                             "down": int(round((1 - by / bu) * 100)) if bu and by < bu * 0.85 else 0})
        if len(branches) < 2:
            branches = []
        for b in branches:
            if b["down"] and not b["here"]:
                things.insert(0, {"kind": "branch", "title": f"{b['area'] or b['name']} was {b['down']}% down yesterday",
                                  "body": f"₹{b['salesY']:,} against about ₹{b['usual']:,} on a usual {datetime.fromtimestamp(y0).strftime('%A')}.",
                                  "action": {"label": "See both branches" if len(branches) == 2 else "See branches", "view": "team"}})
    owed = 0.0
    nxt = ""
    if money:
        for p in db.scalars(select(Purchase).where(Purchase.store_id == s.id, Purchase.status == "added")).all():
            if p.total - p.paid > 0.5:
                owed += p.total - p.paid
                nxt = min(nxt, p.due) if nxt else p.due
    return {"things": things[:4],
            "kpi": {"salesY": ys if money else None, "billsY": yn, "usual": int(usual) if money else None,
                    "appY": sum(o.total for o in app_y) if money else None, "appN": len(app_y),
                    "rating": s.rating or 0, "ratingN": s.rating_n or 0, "owed": _r2(owed) if money else None, "nextDue": nxt},
            "demand": demand[:6], "money": money, "t": int(now_t), "branches": branches,
            "allSalesY": sum(b["salesY"] for b in branches) if branches else None, "allBillsY": sum(b["billsY"] for b in branches) if branches else None}
