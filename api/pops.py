"""Partner day-to-day (Dec 2026): the Today dashboard, the earnings ledger and the bulk report matcher.

Three things a partner looks at all day, each built on data the portal already keeps:

* ``GET /api/partner/today`` — one screen for the counter: the day's orders in three piles (new or waiting on
  you, moving, done), the OP tokens for a clinic, today's and this week's money for the owner, the jobs that are
  waiting on somebody (prescriptions to check, reports to upload, bookings to confirm, refunds, low stock, price
  gaps, papers running out) and who is working.
* ``GET /api/partner/ledger`` (+ ``.csv``) — every completed order with its commission and what is owed which way,
  by day, computed exactly as the admin's monthly settlement is (``api.network.settlement_rows``), with each
  month's payout as the admin recorded it. Nothing here invents a transfer: a month nobody has settled says so.
* ``POST /api/partner/reports/match`` — reads one report file (its name, and its text where the existing reader
  can get at it, on this server) and says which of this lab's open bookings it most likely belongs to, how sure
  it is, and why. It stores nothing and sends nothing; the report still goes out through ``PUT
  /orders/{id}/report`` after a person has checked it.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import storage
from .db import get_db
from .models import (Appointment, LabTest, Message, Order, PartnerUser, Payout, Person, StockBatch, Store, StoreItem,
                     Token, now)
from .network import IST, SETTLED, fee_for, month_bounds
from .partner import LABEL, NEXT_LAB, NEXT_MED, ACTION, me, my_store, porder
from .routes import order_json

r = APIRouter(prefix="/api/partner")

CLOSED = ("delivered", "ready", "cancelled", "refunded", "returned")
MONEY_ROLES = ("owner", "manager")


# ------------------------------------------------------------------------------------------------ time, IST
def _day0(t: int | None = None) -> int:
    d = datetime.fromtimestamp(t or now(), IST)
    return int(datetime(d.year, d.month, d.day, tzinfo=IST).timestamp())


def _week0(t: int | None = None) -> int:
    """Monday 00:00 IST of the week holding t: the week a shop in India talks about."""
    d0 = _day0(t)
    return d0 - datetime.fromtimestamp(d0, IST).weekday() * 86400


def _ymd(t: int) -> str:
    return datetime.fromtimestamp(t, IST).strftime("%Y-%m-%d")


def _month(t: int) -> str:
    return datetime.fromtimestamp(t, IST).strftime("%Y-%m")


# ------------------------------------------------------------------------------------------------ money
def _payouts(db: Session, sid: str) -> dict[str, Payout]:
    return {p.month: p for p in db.scalars(select(Payout).where(Payout.store_id == sid)).all()}


def _pct_for_month(s: Store, p: Payout | None) -> float:
    """A settled month keeps the rate it was settled at; an open one uses today's rate, as the admin's sheet does."""
    if p is not None and p.status != "held":
        return float(p.fee_pct)
    return fee_for(s)


def _payout_json(p: Payout | None, month: str) -> dict:
    cur = month == _month(now())
    if p is None:
        return {"status": "open" if cur else "pending", "month": month,
                "label": "Month still running" if cur else "Payout pending"}
    if p.status == "held":
        return {"status": "held", "month": month, "label": "On hold", "note": p.note or ""}
    return {"status": p.status, "month": month, "label": "Paid" if p.status == "paid" else "Written off",
            "at": p.paid_at, "ref": p.ref or "", "net": p.net}


def ledger(db: Session, s: Store, lo: int, hi: int) -> dict:
    """Completed orders placed in [lo, hi), each with its commission, by the same rules as settlement_rows():
    an order counts in the period it was placed; a refunded one is a refund, not income; cash taken at the door
    means the partner owes the commission, money paid online means we owe them the rest."""
    pays = _payouts(db, s.id)
    orders = db.scalars(select(Order).where(Order.store_id == s.id, Order.created >= lo, Order.created < hi,
                                            Order.status.in_(SETTLED)).order_by(Order.created)).all()
    rows, by_month = [], {}
    for o in orders:
        mon = _month(o.created)
        p = pays.get(mon)
        pct = _pct_for_month(s, p)
        refunded = o.status == "refunded"
        cash = (o.payment or "cod") == "cod"
        gross = 0 if refunded else int(o.total or 0)
        fee = round(gross * pct / 100, 2)
        rows.append({"id": o.id, "t": o.created, "day": _ymd(o.created), "kind": o.kind,
                     "who": (o.member or "").split(" ")[0][:40],
                     "items": ", ".join(str(i.get("name", "")) for i in (o.items or [])[:4])[:160],
                     "payment": "cash" if cash else "online", "status": o.status,
                     "amount": int(o.total or 0), "gross": gross, "refund": int(o.total or 0) if refunded else 0,
                     "feePct": pct, "fee": fee, "net": round(gross - fee, 2),
                     "weOweYou": round(gross - fee, 2) if (gross and not cash) else 0,
                     "youOweUs": fee if (gross and cash) else 0,
                     "payout": _payout_json(p, mon)})
        m = by_month.setdefault(mon, {"pct": pct, "gross": 0, "cash": 0, "online": 0})
        m["gross"] += gross
        m["cash" if cash else "online"] += gross
    # Totals use the admin's own rounding (whole rupees on each month's sums), so a full month here is to the
    # rupee what the admin settles.
    fee = sum(round(m["gross"] * m["pct"] / 100) for m in by_month.values())
    payable = sum(m["online"] - round(m["online"] * m["pct"] / 100) for m in by_month.values())
    due = sum(round(m["cash"] * m["pct"] / 100) for m in by_month.values())
    gross = sum(m["gross"] for m in by_month.values())
    tot = {"orders": sum(1 for x in rows if x["gross"]), "gross": gross, "refunds": sum(x["refund"] for x in rows),
           "refundsN": sum(1 for x in rows if x["refund"]), "cash": sum(m["cash"] for m in by_month.values()),
           "online": sum(m["online"] for m in by_month.values()), "fee": fee, "net": gross - fee,
           "weOweYou": payable, "youOweUs": due}
    return {"rows": rows, "totals": tot}


def _money_brief(db: Session, s: Store) -> dict:
    t = now()
    day, week = ledger(db, s, _day0(t), t + 1)["totals"], ledger(db, s, _week0(t), t + 1)["totals"]
    return {"feePct": fee_for(s), "today": day, "week": week}


def _op_fees(db: Session, s: Store, lo: int, hi: int) -> dict:
    """Consultation fees at a hospital or clinic. Walk-ins pay at the desk (no commission: the app did not bring
    them); a fee paid ahead in the app is held by Urban Health and is not in the monthly statement yet, so it is
    shown as pending and nothing more is claimed about it."""
    if s.kind != "hospital":
        return {}
    docs = {d.id: int(d.fee or 0) for d in db.scalars(select(PartnerUser).where(PartnerUser.store_id == s.id,
                                                                                PartnerUser.role == "doctor")).all()}
    d_lo, d_hi = _ymd(lo), _ymd(hi - 1)
    toks = db.scalars(select(Token).where(Token.store_id == s.id, Token.day >= d_lo, Token.day <= d_hi)).all()
    desk = [t for t in toks if t.paid and t.paid not in ("online", "uhqr")]
    qr = [t for t in toks if t.paid == "uhqr"]          # paid to the Urban Health QR at the desk: ours to settle
    appts = db.scalars(select(Appointment).where(Appointment.store_id == s.id, Appointment.pay == "paid",
                                                 Appointment.slot_date >= d_lo, Appointment.slot_date <= d_hi)).all()
    return {"desk": {"n": len(desk), "amount": sum(docs.get(t.doctor_id, 0) for t in desk)},
            "online": {"n": len(appts) + len(qr), "amount": sum(int(a.fee or 0) for a in appts) + sum(docs.get(t.doctor_id, 0) for t in qr),
                       "status": "pending"}}


# ------------------------------------------------------------------------------------------------ today
def _who(o: Order, j: dict) -> str:
    n = (o.member or "").strip() or (((j.get("family") or {}).get("name")) or "")
    return n.split(" ")[0][:40] or "Family"


def _mini(o: Order, j: dict) -> dict:
    """One order line for Today: enough to act on it in one tap, nothing the order screen does not already show."""
    st = j["status"]
    nxt = [{"to": k, "label": ACTION.get(k, LABEL.get(k, k))} for k in (NEXT_LAB if o.kind == "lab" else NEXT_MED).get(st, [])
           if k not in ("assigned", "cancelled")]
    return {"id": o.id, "kind": o.kind, "who": _who(o, j), "status": st, "label": LABEL.get(st, st.replace("_", " ")),
            "items": [str(i.get("name", "")) for i in (o.items or [])][:6], "n": len(o.items or []), "total": int(o.total or 0),
            "created": o.created, "slot": o.slot or "", "payment": o.payment or "cod",
            "offerLeft": j.get("offerLeft") or 0, "needsVerify": bool(j.get("needsVerify")), "rx": any(i.get("rx") for i in (o.items or [])),
            "agent": (j.get("agent") or {}).get("name", "") if j.get("agent") else "", "canAssign": bool(j.get("canAssign")),
            "hasReport": bool(j.get("hasReport")), "packed": bool((o.pack or {}).get("bill")) if o.kind == "medicine" else False,
            "courier": o.courier or "", "handover": bool((o.pack or {}).get("handover")), "needsCode": bool(j.get("needsCode")),
            "next": nxt}


def _bucket(m: dict) -> str:
    """new · act (waiting on the partner) · going (moving on its own, or with a rider or technician)."""
    st = m["status"]
    if st == "placed":
        return "new"
    if st == "return_requested" or m["needsVerify"]:
        return "act"
    if m["kind"] == "lab":
        if st in ("collected", "processing"):
            return "act"                                  # a report to upload
        if st == "confirmed" and not m["agent"]:
            return "act"                                  # nobody sent yet
        return "going"
    if st == "checking":
        return "act"                                      # to pack
    if st == "packing" and not m["courier"] and not m["handover"]:
        return "act"
    return "going"


def _done_at(o: Order) -> int:
    return next((x.get("t") or 0 for x in reversed(o.timeline or []) if x.get("s") in ("delivered", "ready")), 0) or (o.done_at or 0)


def _exp_months(exp: str, months: int = 2) -> bool:
    try:
        y, m = int(exp[:4]), int(exp[5:7])
    except (ValueError, TypeError):
        return False
    d = datetime.now(IST)
    return (y - d.year) * 12 + (m - d.month) <= months


def _tokens(db: Session, s: Store) -> dict | None:
    if s.kind != "hospital":
        return None
    from .queue import late_of, pace, today
    day = today()
    toks = db.scalars(select(Token).where(Token.store_id == s.id, Token.day == day).order_by(Token.number)).all()
    docs = db.scalars(select(PartnerUser).where(PartnerUser.store_id == s.id, PartnerUser.role == "doctor",
                                                PartnerUser.active == True).order_by(PartnerUser.name)).all()  # noqa: E712
    waits = [max(0, round(((t.called_at or now()) - t.created) / 60)) for t in toks if t.state != "skipped"]
    out = []
    for d in docs:
        mine = [t for t in toks if t.doctor_id == d.id]
        cur = next((t for t in mine if t.state in ("called", "in")), None)
        nxt = next((t for t in mine if t.state == "waiting"), None)
        out.append({"id": d.id, "name": d.name or d.email, "specialty": d.specialty or "",
                    "waiting": sum(1 for t in mine if t.state == "waiting"), "seen": sum(1 for t in mine if t.state == "done"),
                    "now": {"number": cur.number, "who": (cur.member or "").split(" ")[0], "state": cur.state} if cur else None,
                    "next": nxt.number if nxt else None, "late": late_of(db, s.id, d.id, day), "paceMin": pace(db, s.id, d.id, day)})
    return {"day": day, "waiting": sum(1 for t in toks if t.state == "waiting"),
            "inRoom": sum(1 for t in toks if t.state in ("called", "in")), "done": sum(1 for t in toks if t.state == "done"),
            "skipped": sum(1 for t in toks if t.state == "skipped"), "total": len(toks),
            "avgWait": round(sum(waits) / len(waits)) if waits else None, "doctors": out}


def _staff(db: Session, s: Store) -> list[dict]:
    """Who is working: technicians out on a visit, doctors in session, and whoever has signed in today. The
    portal has no rota, so "on duty" means what it can see — never a shift it was not told about."""
    from .partner import LIVE_JOB
    t0, dow = _day0(), ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[datetime.now(IST).weekday()]
    out = []
    people = db.scalars(select(PartnerUser).where(PartnerUser.store_id == s.id, PartnerUser.active == True)).all()  # noqa: E712
    live = {o.agent_id: o.status for o in db.scalars(select(Order).where(Order.store_id == s.id, Order.status.in_(LIVE_JOB),
                                                                       Order.agent_id.is_not(None))).all()}
    role_n = {"owner": "Owner", "manager": "Manager", "staff": "Desk", "doctor": "Doctor", "nurse": "Nurse", "pharmacist": "Pharmacist",
              "pathologist": "Pathologist", "tech": "Technician", "delivery": "Delivery"}
    day = _ymd(t0)
    for p in people:
        signed = (p.last_login or 0) >= t0
        state, tone = "", ""
        if p.role == "doctor":
            tm = p.timings or {}
            if day in (tm.get("leave") or []):
                state, tone = "On leave today", "n"
            elif tm.get(dow):
                state, tone = "OP today " + ", ".join(f"{a}–{b}" for a, b in (tm.get(dow) or [])[:2]), "g"
            elif signed:
                state, tone = "Signed in", "g"
        elif p.role == "tech" and live.get(p.id):
            state, tone = {"en_route": "On the way to a family", "arrived": "At a family's door"}.get(live[p.id], "Has a visit"), "b"
        elif signed:
            state, tone = "Signed in " + datetime.fromtimestamp(p.last_login, IST).strftime("%-I:%M %p").lower(), "g"
        if not state:
            continue
        out.append({"name": (p.name or "").strip() or role_n.get(p.role, p.role), "role": role_n.get(p.role, p.role), "state": state, "tone": tone})
    out.sort(key=lambda x: {"b": 0, "g": 1, "n": 2}.get(x["tone"], 3))
    return out[:12]


def _actions(db: Session, s: Store, u: PartnerUser, minis: list[dict]) -> list[dict]:
    from .onboard import exp_of
    A = []

    def add(key, n, title, sub, go, tone="a"):
        if n:
            A.append({"key": key, "n": n, "title": title, "sub": sub, "go": go, "tone": tone})

    lab_word = "booking" if s.kind == "lab" else "order"
    new = [m for m in minis if m["status"] == "placed"]
    add("confirm", len(new), f"{len(new)} new {lab_word}{'s' if len(new) != 1 else ''} to {'confirm' if s.kind == 'lab' else 'accept'}",
        "They move to the next partner if nobody answers", "today", "r")
    rx = [m for m in minis if m["needsVerify"] and m["status"] != "placed"]
    add("rx", len(rx), f"{len(rx)} prescription{'s' if len(rx) != 1 else ''} to check", "A registered pharmacist signs them off before packing", "orders", "r")
    rep = [m for m in minis if m["kind"] == "lab" and m["status"] in ("collected", "processing")]
    add("reports", len(rep), f"{len(rep)} report{'s' if len(rep) != 1 else ''} to upload", "Drop the PDFs in one go; each is matched to its booking", "bulk")
    asg = [m for m in minis if m["kind"] == "lab" and m["status"] == "confirmed" and not m["agent"] and m["slot"]]
    add("assign", len(asg), f"{len(asg)} home visit{'s' if len(asg) != 1 else ''} without a technician", "Assign someone before the slot", "orders")
    ret = [m for m in minis if m["status"] == "return_requested"]
    add("returns", len(ret), f"{len(ret)} return or refund request{'s' if len(ret) != 1 else ''}", "The family is waiting to hear back", "orders", "r")
    if s.kind == "hospital":
        req = db.scalar(select(func.count(Appointment.id)).where(Appointment.store_id == s.id, Appointment.status == "requested")) or 0
        add("appts", req, f"{req} visit request{'s' if req != 1 else ''} to confirm", "Confirm, offer another time or decline", "appts", "r")
        rf = db.scalar(select(func.count(Appointment.id)).where(Appointment.store_id == s.id, Appointment.pay == "refund_pending")) or 0
        add("vrefund", rf, f"{rf} visit refund{'s' if rf != 1 else ''} still going through", "Razorpay retries each one every minute; nothing to do unless it stays", "appts", "n")
        nofee = db.scalar(select(func.count(PartnerUser.id)).where(PartnerUser.store_id == s.id, PartnerUser.role == "doctor",
                                                                    PartnerUser.active == True, PartnerUser.fee <= 0)) or 0  # noqa: E712
        add("fees", nofee, f"{nofee} doctor{'s' if nofee != 1 else ''} without a consultation fee", "Families cannot book them online until there is one", "profile", "n")
    if s.kind == "pharmacy":
        low = db.scalar(select(func.count(StoreItem.id)).where(StoreItem.store_id == s.id, StoreItem.stock <= 10)) or 0
        add("low", low, f"{low} medicine{'s' if low != 1 else ''} running low", "10 or fewer left on the shelf", "dstock")
        mon = datetime.now(IST)
        soon = f"{mon.year + (mon.month + 2 > 12):04d}-{((mon.month + 1) % 12) + 1:02d}"
        exp = db.scalar(select(func.count(StockBatch.id)).where(StockBatch.store_id == s.id, StockBatch.qty > 0,
                                                                StockBatch.exp != "", StockBatch.exp <= soon)) or 0
        add("expiry", exp, f"{exp} batch{'es' if exp != 1 else ''} expiring within 2 months", "Return them to the supplier or sell first", "dstock", "n")
        priced = db.scalar(select(func.count(StoreItem.id)).where(StoreItem.store_id == s.id)) or 0
        add("prices", 1 if priced == 0 else 0, "No medicines priced yet", "Families can only order what has a price", "prices")
    if s.kind == "lab":
        priced = db.scalar(select(func.count(LabTest.id)).where(LabTest.store_id == s.id)) or 0
        if priced < 10:
            add("prices", 1, "Only %d test%s priced" % (priced, "" if priced == 1 else "s"), "Families can only book tests that have a price", "prices", "n")
    # papers running out: the shop's licence, and anybody here whose council registration lapses
    today, soon30 = _ymd(now()), _ymd(now() + 30 * 86400)
    lic = exp_of(s.profile or {})
    if lic and lic <= soon30:
        add("licence", 1, "Licence " + ("has expired" if lic < today else "expires " + datetime.strptime(lic, "%Y-%m-%d").strftime("%-d %b")),
            "Orders stop the day it lapses. Upload the renewal in Profile", "profile", "r" if lic < today else "a")
    regs = db.scalars(select(PartnerUser).where(PartnerUser.store_id == s.id, PartnerUser.active == True,  # noqa: E712
                                                PartnerUser.reg_expiry != "", PartnerUser.reg_expiry <= soon30)).all()
    if regs:
        names = ", ".join((p.name or p.role) for p in regs[:3])
        add("regs", len(regs), f"{len(regs)} registration{'s' if len(regs) != 1 else ''} expiring", names, "profile" if any(p.id == u.id for p in regs) else "team",
            "r" if any(p.reg_expiry < today for p in regs) else "a")
    unread = db.scalar(select(func.count(Message.id)).where(Message.store_id == s.id, Message.sender == "family",
                                                            Message.read_partner == False)) or 0  # noqa: E712
    add("msgs", unread, f"{unread} unread message{'s' if unread != 1 else ''}", "From families with an order or visit here", "msgs", "n")
    order = {"r": 0, "a": 1, "n": 2}
    A.sort(key=lambda a: order.get(a["tone"], 3))
    return A


@r.get("/today")
def today(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Everything the Today screen shows, in one round trip (it refreshes every few seconds while open)."""
    s = my_store(db, u)
    t0 = _day0()
    open_q = select(Order).where(Order.store_id == s.id, Order.status.notin_(CLOSED))
    if u.role == "tech":
        open_q = open_q.where(Order.agent_id == u.id)
    if u.role == "delivery":
        open_q = open_q.where(Order.kind == "medicine")
    opened = db.scalars(open_q.order_by(Order.created).limit(80)).all()
    minis = []
    for o in opened:
        j = porder(db, o)
        if j["status"] in CLOSED:
            continue
        m = _mini(o, j)
        m["bucket"] = _bucket(m)
        minis.append(m)
    done_q = select(Order).where(Order.store_id == s.id, Order.status.in_(("delivered", "ready")), Order.created >= t0 - 14 * 86400)
    if u.role == "tech":
        done_q = done_q.where(Order.agent_id == u.id)
    done = []
    for o in db.scalars(done_q.order_by(Order.created.desc()).limit(200)).all():
        at = _done_at(o)
        if at >= t0:
            done.append({"id": o.id, "kind": o.kind, "who": (o.member or "Family").split(" ")[0][:40], "status": o.status,
                         "label": LABEL.get(o.status, o.status), "items": [str(i.get("name", "")) for i in (o.items or [])][:6],
                         "n": len(o.items or []), "total": int(o.total or 0), "at": at, "bucket": "done"})
    done.sort(key=lambda x: -x["at"])
    from .partner import _host_state
    out = {"day": _ymd(t0), "t": now(),
           "store": {"kind": s.kind, "name": s.name, "active": s.active, "hostState": _host_state(db, s)},
           "orders": {"new": [m for m in minis if m["bucket"] == "new"], "act": [m for m in minis if m["bucket"] == "act"],
                      "going": [m for m in minis if m["bucket"] == "going"], "done": done[:30],
                      "counts": {"new": sum(1 for m in minis if m["bucket"] == "new"), "act": sum(1 for m in minis if m["bucket"] == "act"),
                                 "going": sum(1 for m in minis if m["bucket"] == "going"), "done": len(done),
                                 "todayPlaced": db.scalar(select(func.count(Order.id)).where(Order.store_id == s.id, Order.created >= t0)) or 0}},
           "tokens": _tokens(db, s) if u.role not in ("tech", "delivery") else None,
           "actions": _actions(db, s, u, minis) if u.role not in ("tech", "delivery") else [],
           "staff": _staff(db, s) if u.role not in ("tech", "delivery") else [],
           "money": None}
    if u.role in MONEY_ROLES:
        out["money"] = _money_brief(db, s)
        if s.kind == "hospital":
            out["money"]["op"] = {"today": _op_fees(db, s, t0, t0 + 86400), "week": _op_fees(db, s, _week0(), t0 + 86400)}
    return out


# ------------------------------------------------------------------------------------------------ ledger
def _owner_or_manager(u: PartnerUser = Depends(me)) -> PartnerUser:
    if u.role not in MONEY_ROLES:
        raise HTTPException(403, "Earnings are for the owner and managers.")
    return u


def _range(frm: str, to: str) -> tuple[int, int]:
    try:
        a = datetime.strptime(frm, "%Y-%m-%d").replace(tzinfo=IST)
        b = datetime.strptime(to, "%Y-%m-%d").replace(tzinfo=IST) + timedelta(days=1)
    except ValueError:
        raise HTTPException(400, "Dates as YYYY-MM-DD.")
    if b <= a:
        raise HTTPException(400, "The end date is before the start.")
    if (b - a).days > 92:
        raise HTTPException(400, "Up to three months at a time.")
    return int(a.timestamp()), int(b.timestamp())


@r.get("/ledger")
def get_ledger(frm: str = "", to: str = "", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_owner_or_manager)):
    """Earnings for a range of days (default: this week so far), order by order, with each month's payout."""
    s = my_store(db, u)
    if not frm:
        lo, hi = _week0(), _day0() + 86400
    else:
        lo, hi = _range(frm, to or frm)
    L = ledger(db, s, lo, hi)
    days, d = [], lo
    while d < hi:
        k = _ymd(d)
        rs = [x for x in L["rows"] if x["day"] == k]
        g = sum(x["gross"] for x in rs)
        fee = sum(x["fee"] for x in rs)
        days.append({"day": k, "orders": sum(1 for x in rs if x["gross"]), "gross": g, "fee": round(fee, 2),
                     "net": round(g - fee, 2), "refunds": sum(x["refund"] for x in rs)})
        d += 86400
    months, m = [], datetime.fromtimestamp(lo, IST).replace(day=1)
    pays = _payouts(db, s.id)
    from .network import settlement_rows
    while int(m.timestamp()) < hi:
        key = m.strftime("%Y-%m")
        row = next((x for x in settlement_rows(db, key) if x["storeId"] == s.id), None)
        months.append({"month": key, "payout": _payout_json(pays.get(key), key),
                       "orders": row["orders"] if row else 0, "gross": row["gross"] if row else 0, "fee": row["fee"] if row else 0,
                       "weOweYou": row["payableToPartner"] if row else 0, "youOweUs": row["dueFromPartner"] if row else 0,
                       "net": row["net"] if row else 0})
        m = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
    bank = (s.profile or {})
    return {"from": _ymd(lo), "to": _ymd(hi - 1), "feePct": fee_for(s), "agreed": s.commission_pct is not None,
            "totals": L["totals"], "days": days, "orders": L["rows"][::-1], "months": months,
            "op": _op_fees(db, s, lo, hi) or None,
            "bank": {"last4": bank.get("bankLast4", ""), "name": bank.get("bankName", "")} if bank.get("bankLast4") else None}


@r.get("/ledger.csv")
def ledger_csv(frm: str = "", to: str = "", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_owner_or_manager)):
    s = my_store(db, u)
    lo, hi = (_week0(), _day0() + 86400) if not frm else _range(frm, to or frm)
    L = ledger(db, s, lo, hi)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "time", "order_id", "kind", "patient_first_name", "items", "payment", "status", "amount_inr", "commission_pct",
                "commission_inr", "your_earning_inr", "we_owe_you_inr", "you_owe_us_inr", "refund_inr", "payout_status", "payout_date", "payout_ref"])
    for x in L["rows"]:
        p = x["payout"]
        when = datetime.fromtimestamp(x["t"], IST)
        # a cell starting with = + - @ is a formula to a spreadsheet; names and items come from families
        safe = lambda v: ("'" + v) if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v   # noqa: E731
        w.writerow([when.strftime("%Y-%m-%d"), when.strftime("%H:%M"), x["id"], x["kind"], safe(x["who"]), safe(x["items"]), x["payment"], x["status"],
                    x["amount"], x["feePct"], f"{x['fee']:.2f}", f"{x['net']:.2f}", f"{x['weOweYou']:.2f}", f"{x['youOweUs']:.2f}", x["refund"],
                    p["label"], datetime.fromtimestamp(p["at"], IST).strftime("%Y-%m-%d") if p.get("at") else "", p.get("ref", "")])
    t = L["totals"]
    w.writerow([])
    w.writerow(["total", "", "", "", "", "", "", "", t["gross"], "", t["fee"], t["net"], t["weOweYou"], t["youOweUs"], t["refunds"], "", "", ""])
    name = f"earnings-{_ymd(lo)}-to-{_ymd(hi - 1)}.csv"
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"',
                                                                                  "Cache-Control": "private, no-store"})


# ------------------------------------------------------------------------------------------------ bulk report matching
REPORT_OPEN = ("confirmed", "assigned", "en_route", "arrived", "collected", "processing")


def _norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]+", " ", (s or "").upper()).strip()


def _dob_forms(dob: str) -> list[str]:
    try:
        d = datetime.strptime(dob[:10], "%Y-%m-%d")
    except ValueError:
        return []
    return list({d.strftime(f) for f in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%d %b %Y", "%d/%m/%y")})


def _clues(db: Session, o: Order) -> dict:
    """What a report file could carry that ties it to this booking. Kept on the server; only the verdict leaves."""
    names = set()
    for n in (o.member, (o.addr or {}).get("name")):
        if n and len(n.strip()) >= 2:
            names.add(_norm(n))
    dob = ""
    if o.member_id:
        p = db.get(Person, o.member_id)
        if p and p.household_id == o.household_id:
            if p.name:
                names.add(_norm(p.name))
            try:
                from .people import profile
                dob = profile(p).get("dob", "") or ""
            except Exception:
                dob = ""
    phone = re.sub(r"\D", "", (o.addr or {}).get("phone", "") or "")[-10:]
    return {"id": o.id.upper(), "short": o.id[-6:].upper(), "sample": _norm(o.sample_id or ""), "names": [n for n in names if n],
            "phone": phone if len(phone) == 10 else "", "dob": _dob_forms(dob) if dob else [],
            "tests": [_norm(str(i.get("name", ""))) for i in (o.items or []) if len(str(i.get("name", ""))) >= 3]}


def score(hay: str, digits: str, raw: str, c: dict) -> tuple[float, list[str]]:
    """How strongly one file points at one booking, 0..1, and the reasons in words. Independent clues combine as
    1 − Π(1 − p): an order number alone is enough; a name alone never is."""
    why, ps = [], []
    words = f" {hay} "
    if c["sample"] and len(c["sample"].replace(" ", "")) >= 4 and f" {c['sample']} " in words:
        ps.append(0.97); why.append("sample ID")
    if f" {c['id']} " in words:
        ps.append(0.97); why.append("order number")
    elif f" {c['short']} " in words:          # "UH-3F9A1B", the sample label the app prints when there is no barcode
        ps.append(0.85); why.append("order number (last 6)")
    full = [n for n in c["names"] if " " in n]
    if any(f" {n} " in words for n in full):
        ps.append(0.6); why.append("full name")
    elif any(f" {n.split(' ')[0]} " in words for n in c["names"] if len(n.split(" ")[0]) >= 3):
        ps.append(0.25); why.append("first name")
    if c["phone"] and c["phone"] in digits:
        ps.append(0.65); why.append("phone number")
    if c["dob"] and any(f in raw for f in c["dob"]):
        ps.append(0.4); why.append("date of birth")
    if c["tests"] and any(f" {t} " in words for t in c["tests"]):
        ps.append(0.1); why.append("test name")
    p = 1.0
    for x in ps:
        p *= (1 - x)
    return round(1 - p, 3), why


def level(best: float, second: float) -> str:
    if best >= 0.9 and best - second >= 0.25:
        return "high"
    if best >= 0.6 and best - second >= 0.15:
        return "medium"
    return "low"


@r.post("/reports/match")
async def match_report(request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Which open booking is this report for? Reads the file name and, for text PDFs and photos the existing
    reader can manage, the words on it — here, on our server. Nothing is stored and nothing is sent."""
    if u.role in ("tech", "delivery"):
        raise HTTPException(403, "Reports are checked at the lab.")
    s = my_store(db, u)
    data = await request.body()
    mime = (request.headers.get("content-type") or "").split(";")[0].strip()
    if not data or len(data) > storage.MAX_FILE:
        raise HTTPException(413, "PDF up to 15 MB")
    if mime not in ("application/pdf", "image/jpeg", "image/png"):
        raise HTTPException(415, "PDF or image only")
    name = (request.headers.get("x-file-name") or "")[:160]
    text = ""
    try:
        from . import ai
        text = ai.readable_text(data, mime)[0][:20000]
    except Exception as e:          # an unreadable file is matched on its name alone, and says so
        print("[pops] report text unreadable:", type(e).__name__, flush=True)
    raw = (re.sub(r"\.(pdf|jpe?g|png)$", "", name, flags=re.I).replace("_", " ") + "\n" + text)
    hay = _norm(raw)
    digits = re.sub(r"\D", "", raw)
    cands = db.scalars(select(Order).where(Order.store_id == s.id, Order.kind == "lab", Order.status.in_(REPORT_OPEN))
                       .order_by(Order.created.desc()).limit(300)).all()
    scored = []
    for o in cands:
        sc, why = score(hay, digits, raw.upper(), _clues(db, o))
        if sc > 0:
            scored.append((sc, why, o))
    scored.sort(key=lambda x: -x[0])
    best = scored[0][0] if scored else 0
    second = scored[1][0] if len(scored) > 1 else 0
    lv = level(best, second) if scored else "low"
    top = [{"orderId": o.id, "score": sc, "why": why, "who": (o.member or "").split(" ")[0][:40],
            "tests": [str(i.get("name", "")) for i in (o.items or [])][:4]} for sc, why, o in scored[:3]]
    note = "" if text.strip() else ("Only the file name could be read." if mime == "application/pdf" else "Only the file name could be read from this photo.")
    if scored and lv == "low" and best >= 0.6:
        note = "Two bookings look alike; choose the right one."
    return {"name": name, "read": bool(text.strip()), "level": lv, "best": top[0]["orderId"] if top and lv != "low" else "",
            "matches": top, "note": note}
