"""Urban Health for partners, as software they subscribe to (11 Dec 2026).

Families use Urban Health free, always (api/launch.py). Partners pay:

    Listed   free     orders and bookings from the app; a small commission on those orders only (default 3%)
    Daily    ₹499 a month or ₹4,999 a year · hospitals ₹1,499 or ₹14,999
             the software they run their counter, lab, desk or OPD on: billing, queue, hall TV, staff logins, reports
    Group    Daily, plus ₹399 a month (₹3,990 a year) for each extra branch

    Launch offer for new partners: Daily free for 90 days and 0% commission for 180 days.

Prices are before GST unless the admin says they include it. Everything here is admin-editable (Setting "saas"), so a
price change is a form in the admin console, not a release. Nothing is charged without the owner paying on the plan page
(Razorpay), or the admin recording a payment that arrived another way.

Self-serve: a lab, pharmacy, clinic, hospital or blood bank signs up at /partner with an emailed code and is working in
minutes, on a Daily trial. The store is unverified until the partner team checks the licence, and families do not see an
unverified store, so "set up fast" never means "listed unchecked".
"""
from __future__ import annotations

import html
import os
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, object_session
from sqlalchemy.orm.attributes import flag_modified

from .fieldcrypt import email_key
from .db import get_db
from .models import Admin, PartnerApplication, PartnerUser, Setting, Store, StoreInvoice, StorePlan, now

IST = timezone(timedelta(hours=5, minutes=30))
DAY = 86400
PLANS = ("listed", "daily", "group")
NAMES = {"listed": "Listed", "daily": "Pro", "group": "Enterprise"}
KINDS = ("pharmacy", "lab", "hospital", "clinic", "bloodbank")   # a clinic is a hospital-kind store marked small
KIND_WORD = {"pharmacy": "Pharmacy", "lab": "Diagnostic lab", "hospital": "Hospital", "clinic": "Clinic", "bloodbank": "Blood bank"}

DEFAULT = {
    "daily": {"month": 499, "year": 4999},          # pharmacy, lab, clinic, blood bank
    "hospital": {"month": 1499, "year": 14999},     # a hospital's Daily
    "branch": {"month": 399, "year": 3990},         # Group: each branch after the first
    "commission": 3.0,                              # % on orders the app brings; walk-ins and their own customers: nothing
    "gst": 18,
    "gstIncluded": False,
    "offer": True,                                  # the launch offer for partners who join while it is on
    "trialDays": 90,
    "zeroCommissionDays": 180,
    "graceDays": 7,
}
NUM_KEYS = {"commission": (0.0, 40.0), "gst": (0, 28), "trialDays": (0, 365), "zeroCommissionDays": (0, 730), "graceDays": (0, 60)}


# ---- prices and the offer ---------------------------------------------------------------------------------------------------
def _env_rate() -> float | None:
    """PARTNER_FEE_PCT, the platform rate before 11 Dec 2026, still sets it when nothing is saved in the admin console."""
    try:
        return float(os.environ["PARTNER_FEE_PCT"]) if os.environ.get("PARTNER_FEE_PCT", "").strip() else None
    except ValueError:
        return None


def config(db: Session) -> dict:
    row = db.get(Setting, "saas")
    v = dict(row.value or {}) if row else {}
    out = {**DEFAULT, **{k: v[k] for k in DEFAULT if k in v}}
    if "commission" not in v and _env_rate() is not None:
        out["commission"] = _env_rate()
    for k in ("daily", "hospital", "branch"):
        out[k] = {**DEFAULT[k], **(v.get(k) or {})}
    return out


def price_kind(s: Store) -> str:
    """A clinic is a hospital-kind store (one desk, one doctor or a few) and pays the standard price."""
    return "clinic" if s.kind == "hospital" and (s.profile or {}).get("clinic") else s.kind


def price_for(cfg: dict, kind: str) -> dict:
    return cfg["hospital"] if kind == "hospital" else cfg["daily"]


def quote(cfg: dict, kind: str, plan: str, period: str, branches: int = 1) -> dict:
    """What a plan costs for one period: {base, gst, total, months}. Group counts this branch in the Daily price."""
    if plan == "listed":
        return {"base": 0, "gst": 0, "total": 0, "months": 0}
    period = "year" if period == "year" else "month"
    b = max(1, int(branches or 1)) if plan == "group" else 1
    amount = int(price_for(cfg, kind)[period]) + int(cfg["branch"][period]) * (b - 1)
    g = int(cfg["gst"] or 0)
    if cfg.get("gstIncluded"):
        base = round(amount * 100 / (100 + g)) if g else amount
        return {"base": base, "gst": amount - base, "total": amount, "months": 12 if period == "year" else 1}
    tax = round(amount * g / 100)
    return {"base": amount, "gst": tax, "total": amount + tax, "months": 12 if period == "year" else 1}


# ---- a store's subscription -------------------------------------------------------------------------------------------------
def row_for(db: Session, s: Store) -> StorePlan:
    # A hospital's in-house pharmacy or lab runs on the hospital's plan: one subscription for the campus (api/campus.py)
    if s is not None and s.kind != "hospital" and (s.profile or {}).get("campus"):
        from .campus import root_of
        root = root_of(db, s)
        if root is not None and root.id != s.id:
            return row_for(db, root)
    r = db.get(StorePlan, s.id)
    if r:
        return r
    # a store from before 11 Dec 2026: on whatever plan its profile says (Listed for nearly all), nothing owed
    plan = (s.profile or {}).get("plan") or "listed"
    r = StorePlan(store_id=s.id, plan=plan if plan in PLANS else "listed", source="existing")
    db.add(r)
    db.flush()
    return r


def status_of(r: StorePlan | None, cfg: dict, t: int | None = None) -> str:
    """free (Listed) · trial · active · grace · lapsed"""
    t = t or now()
    if not r or r.plan == "listed":
        return "free"
    if (r.trial_until or 0) > t and (r.paid_until or 0) <= t:
        return "trial"
    if (r.paid_until or 0) > t:
        return "active"
    end = max(r.paid_until or 0, r.trial_until or 0)
    if end and end + int(cfg["graceDays"]) * DAY > t:
        return "grace"
    return "lapsed"


def runs_until(r: StorePlan | None) -> int | None:
    """The last moment the Daily tools are paid or on trial for."""
    if not r or r.plan == "listed":
        return None
    return max(r.paid_until or 0, r.trial_until or 0) or None


def commission(s: Store, cfg: dict | None = None, r: StorePlan | None = None, t: int | None = None) -> float:
    """This partner's rate on orders the app brings. A rate agreed with the partner (Store.commission_pct) wins; then the
    launch offer's 0%; then the platform rate."""
    if s is not None and s.commission_pct is not None:
        return float(s.commission_pct)
    db = object_session(s) if s is not None else None
    if cfg is None:
        cfg = config(db) if db is not None else DEFAULT
    if r is None and db is not None and s is not None:
        r = db.get(StorePlan, s.id)
    if r and (r.commission_free_until or 0) > (t or now()):
        return 0.0
    return float(cfg["commission"])


def state(db: Session, s: Store) -> dict:
    cfg = config(db)
    r = row_for(db, s)
    st = status_of(r, cfg)
    t = now()
    until = runs_until(r)
    pk = price_kind(s)
    p = price_for(cfg, pk)
    offers = {pl: {per: quote(cfg, pk, pl, per, r.branches if pl == "group" else 1) for per in ("month", "year")} for pl in ("daily", "group")}
    return {"plan": r.plan, "name": NAMES.get(r.plan, r.plan), "status": st, "period": r.period, "branches": r.branches,
            "trialUntil": r.trial_until, "paidUntil": r.paid_until, "runsUntil": until,
            "daysLeft": max(0, (until - t + DAY - 1) // DAY) if until and until > t else 0,
            "cancelAtEnd": bool(r.cancel_at_end),
            "commission": commission(s, cfg, r, t), "commissionFreeUntil": r.commission_free_until if (r.commission_free_until or 0) > t else None,
            "agreedCommission": s.commission_pct,
            "prices": {"daily": p, "branch": cfg["branch"], "gst": cfg["gst"], "gstIncluded": bool(cfg["gstIncluded"]), "platformCommission": cfg["commission"]},
            "quotes": offers, "graceDays": cfg["graceDays"], "kind": s.kind, "priceKind": pk}


def _invoice_no(db: Session) -> str:
    ym = datetime.now(IST).strftime("%Y%m")
    n = (db.scalar(select(func.count(StoreInvoice.id)).where(StoreInvoice.number.like(f"UHP-{ym}-%"))) or 0) + 1
    return f"UHP-{ym}-{n:05d}"


def activate(db: Session, s: Store, inv: StoreInvoice, provider: str, ref: str, by: str) -> StoreInvoice:
    """Mark the invoice paid and move the paid-until date on. Paying during the trial starts after the trial, so a partner
    who pays early never loses trial days."""
    r = row_for(db, s)
    t = now()
    start = max(t, r.paid_until or 0, r.trial_until or 0) if r.plan in ("daily", "group") else t
    days = 365 if inv.period == "year" else 30
    r.plan, r.period, r.branches, r.cancel_at_end = inv.plan, inv.period, inv.branches, False
    r.paid_until = start + days * DAY
    inv.status, inv.provider, inv.ref, inv.by, inv.paid_at = "paid", provider, (ref or "")[:80], (by or "")[:160], t
    inv.covers_from, inv.covers_to = start, r.paid_until
    inv.number = inv.number or _invoice_no(db)
    pr = dict(s.profile or {})          # the old plan page read the plan from the profile; keep it in step
    pr["plan"] = inv.plan
    pr.pop("planReq", None)
    s.profile = pr
    flag_modified(s, "profile")
    return inv


def gateway() -> str:
    if os.getenv("RAZORPAY_KEY_ID"):
        return "razorpay"
    return "demo" if os.getenv("APP_ENV", "production") != "production" else "manual"


def inv_json(i: StoreInvoice) -> dict:
    return {"id": i.id, "number": i.number, "plan": i.plan, "name": NAMES.get(i.plan, i.plan), "period": i.period, "branches": i.branches,
            "base": i.base, "gst": i.gst, "total": i.total, "status": i.status, "provider": i.provider, "ref": i.ref,
            "from": i.covers_from, "to": i.covers_to, "t": i.t, "paidAt": i.paid_at}


# ---- partner side: /api/partner/billing ----------------------------------------------------------------------------------
def _store(db: Session, u: PartnerUser) -> Store:
    s = db.get(Store, u.store_id)
    if s is None:
        raise HTTPException(404, "Store not found.")
    return s


def _owner(u: PartnerUser) -> None:
    if u.role != "owner":
        raise HTTPException(403, "Only the owner can change the plan or pay.")


# ---- request bodies (module level, so FastAPI can read the annotations) ----------------------------------------------
class CheckoutIn(BaseModel):
    plan: str
    period: str = "month"
    branches: int = Field(1, ge=1, le=200)


class ConfirmIn(BaseModel):
    invoice: str
    orderId: str
    paymentId: str
    signature: str


class PlanIn(BaseModel):
    plan: str


class ConfigIn(BaseModel):
    daily: dict | None = None
    hospital: dict | None = None
    branch: dict | None = None
    commission: float | None = None
    gst: int | None = None
    gstIncluded: bool | None = None
    offer: bool | None = None
    trialDays: int | None = None
    zeroCommissionDays: int | None = None
    graceDays: int | None = None


class StoreIn(BaseModel):
    plan: str | None = None
    branches: int | None = Field(None, ge=1, le=200)
    extendTrialDays: int | None = Field(None, ge=1, le=365)
    endTrial: bool = False
    commission: float | None = None          # an agreed rate for this partner
    clearCommission: bool = False            # back to the platform rate (and the offer, if it still runs)
    zeroCommissionDays: int | None = Field(None, ge=0, le=730)
    note: str = ""


class PaidIn(BaseModel):
    plan: str = "daily"
    period: str = "month"
    branches: int = Field(1, ge=1, le=200)
    total: int | None = Field(None, ge=0, le=10_000_000)   # what arrived, if it differs from the price list
    ref: str = ""
    invoice: str = ""        # a pending invoice this pays, if there is one


def partner_router():
    from .partner import me
    pr = APIRouter(prefix="/api/partner")

    @pr.get("/billing")
    def billing(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
        s = _store(db, u)
        out = state(db, s)
        invs = db.scalars(select(StoreInvoice).where(StoreInvoice.store_id == s.id, StoreInvoice.status != "void").order_by(StoreInvoice.t.desc()).limit(36)).all()
        out.update({"invoices": [inv_json(i) for i in invs], "owner": u.role == "owner", "gateway": gateway(),
                    "keyId": os.getenv("RAZORPAY_KEY_ID", ""), "verified": bool(s.verified)})
        return out

    @pr.post("/billing/checkout")
    def checkout(body: CheckoutIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
        _owner(u)
        if body.plan not in ("daily", "group"):
            raise HTTPException(400, "Choose Pro or Enterprise.")
        if body.plan == "group" and body.branches < 2:
            raise HTTPException(400, "Enterprise is for two or more branches. Choose Pro for one.")
        s = _store(db, u)
        cfg = config(db)
        q = quote(cfg, price_kind(s), body.plan, body.period, body.branches)
        period = "year" if body.period == "year" else "month"
        inv = StoreInvoice(store_id=s.id, plan=body.plan, period=period, branches=body.branches if body.plan == "group" else 1,
                           base=q["base"], gst=q["gst"], total=q["total"], by=u.name or u.email)
        db.add(inv)
        db.flush()
        from .activity import act
        g = gateway()
        if g == "razorpay":
            from .payments import create_order
            o = create_order(q["total"], f"{inv.id}")
            inv.order_ref = o["orderId"]
            act(db, u, "plan", f"Started paying for {NAMES[body.plan]} ({period}): ₹{q['total']}")
            return {"action": "pay", "invoice": inv.id, **o, "name": s.name, "email": u.email, "phone": u.phone}
        if g == "demo":     # a test server: no money moves, the plan switches at once
            activate(db, s, inv, "demo", "", u.name or u.email)
            act(db, u, "plan", f"Moved to {NAMES[body.plan]} ({period}) · test mode")
            return {"action": "done", "invoice": inv_json(inv), "billing": state(db, s)}
        # production without a payment gateway: the invoice waits; the partner team sends a link or confirms a transfer
        act(db, u, "plan", f"Asked to pay for {NAMES[body.plan]} ({period}): ₹{q['total']}")
        _tell_team(f"[Admin] Plan payment to collect · {s.name}", f"{s.name} ({s.kind}, {s.city}) wants {NAMES[body.plan]} {period}ly: ₹{q['total']} incl. GST.\n"
                   f"Collect it and record it in Admin › Settlements › SaaS & plans. Invoice {inv.id}.")
        return {"action": "manual", "invoice": inv_json(inv),
                "message": f"Thanks. Our partner team will send you a payment link for ₹{q['total']:,} within one working day. Your plan keeps running meanwhile."}

    @pr.post("/billing/confirm")
    def confirm(body: ConfirmIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
        _owner(u)
        inv = db.get(StoreInvoice, body.invoice)
        if not inv or inv.store_id != u.store_id or inv.order_ref != body.orderId:
            raise HTTPException(404, "Payment not found.")
        if inv.status == "paid":
            return {"ok": True, "invoice": inv_json(inv)}
        from .payments import verify_payment
        if not verify_payment(body.orderId, body.paymentId, body.signature):
            raise HTTPException(400, "The payment could not be verified. Nothing was charged twice; contact partner@urbanhealth.in if money left your account.")
        s = _store(db, u)
        activate(db, s, inv, "razorpay", body.paymentId, u.name or u.email)
        from .activity import act
        act(db, u, "plan", f"Paid {inv.number}: ₹{inv.total}")
        return {"ok": True, "invoice": inv_json(inv), "billing": state(db, s)}

    @pr.post("/billing/plan")
    def change(body: PlanIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
        """Moving down to Listed. Paid time is kept: the store moves at the end of it. Moving up goes through checkout."""
        _owner(u)
        if body.plan != "listed":
            raise HTTPException(400, "Choose a period and pay to move to Pro or Enterprise.")
        s = _store(db, u)
        r = row_for(db, s)
        t = now()
        if (r.paid_until or 0) > t:
            r.cancel_at_end = True
            msg = "You stay on " + NAMES[r.plan] + " until the paid time ends, then move to Listed."
        else:
            r.plan, r.trial_until, r.cancel_at_end = "listed", None, False
            msg = "You are on Listed. Orders from the app keep coming; the Pro tools stop."
        from .activity import act
        act(db, u, "plan", msg)
        return {"ok": True, "message": msg, "billing": state(db, s)}

    @pr.post("/billing/resume")
    def resume(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
        _owner(u)
        s = _store(db, u)
        r = row_for(db, s)
        r.cancel_at_end = False
        return {"ok": True, "billing": state(db, s)}

    @pr.get("/billing/invoices/{iid}", response_class=HTMLResponse)
    def invoice_page(iid: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
        inv = db.get(StoreInvoice, iid)
        if not inv or inv.store_id != u.store_id or inv.status != "paid":
            raise HTTPException(404)
        return HTMLResponse(invoice_html(db, inv), headers={"Cache-Control": "no-store"})

    return pr


def invoice_html(db: Session, inv: StoreInvoice) -> str:
    """A printable GST invoice (Print → Save as PDF). The seller's details come from the same legal settings as the policies."""
    s = db.get(Store, inv.store_id)
    if s is None:
        raise HTTPException(404)
    e = html.escape
    seller = os.getenv("LEGAL_ENTITY", "Urban Health")
    addr = os.getenv("LEGAL_ADDRESS", "Chennai, Tamil Nadu, India")
    gstin = os.getenv("LEGAL_GSTIN", "").strip()
    d = lambda ts: datetime.fromtimestamp(ts, IST).strftime("%d %b %Y") if ts else "—"
    what = f"Urban Health {NAMES.get(inv.plan, inv.plan)} plan · {'1 year' if inv.period == 'year' else '1 month'}" + (f" · {inv.branches} branches" if inv.plan == "group" else "")
    rate = round(inv.gst * 100 / inv.base) if inv.base else 0
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(inv.number)} · Urban Health</title>
<style>body{{font-family:Inter,Segoe UI,Arial,sans-serif;color:#0B1220;max-width:760px;margin:32px auto;padding:0 24px}}h1{{font-size:26px;margin:0}}
.top{{display:flex;justify-content:space-between;gap:24px;border-bottom:1px solid #E6E9EF;padding-bottom:18px;margin-bottom:18px}}.m{{color:#5B6474;font-size:14px;line-height:1.5}}
table{{width:100%;border-collapse:collapse;margin:18px 0}}td,th{{text-align:left;padding:10px 8px;border-bottom:1px solid #EEF0F4;font-size:14.5px}}th{{color:#5B6474;font-weight:600}}
td.r,th.r{{text-align:right}}.tot td{{font-weight:700;font-size:16px;border-bottom:0}}button{{margin-top:18px;height:42px;padding:0 18px;border:0;border-radius:12px;background:#1D5BD8;color:#fff;font-weight:600}}
@media print{{button{{display:none}}}}</style></head><body>
<div class="top"><div><h1>Tax invoice</h1><div class="m">{e(inv.number)}<br>Paid {d(inv.paid_at)}</div></div>
<div class="m" style="text-align:right"><b style="color:#0B1220">{e(seller)}</b><br>{e(addr)}{f"<br>GSTIN {e(gstin)}" if gstin else ""}</div></div>
<div class="m"><b style="color:#0B1220">Billed to</b><br>{e(s.name)}<br>{e(", ".join(x for x in (s.address, s.area, s.city) if x))}{f"<br>GSTIN {e(s.gstin)}" if getattr(s, "gstin", "") else ""}</div>
<table><tr><th>Description</th><th>Period</th><th class="r">Amount</th></tr>
<tr><td>{e(what)}<br><span class="m">SAC 998314 · software as a service</span></td><td>{d(inv.covers_from)} to {d(inv.covers_to)}</td><td class="r">₹{inv.base:,}</td></tr>
<tr><td>GST {rate}%</td><td></td><td class="r">₹{inv.gst:,}</td></tr>
<tr class="tot"><td>Total paid</td><td></td><td class="r">₹{inv.total:,}</td></tr></table>
<div class="m">Paid by {e({"razorpay": "Razorpay", "manual": "bank transfer / UPI", "demo": "test mode"}.get(inv.provider, inv.provider))}{f" · ref {e(inv.ref)}" if inv.ref else ""}. Questions: partner@urbanhealth.in</div>
<button onclick="print()">Print or save as PDF</button></body></html>"""


def _tell_team(subject: str, text: str) -> None:
    to = os.getenv("ADMIN_ALERT_EMAIL") or os.getenv("LEGAL_EMAIL") or ""
    if not to:
        return
    try:
        from . import messaging
        messaging.mail(to, subject, text)
    except Exception as e:
        print("[saas] team mail failed:", str(e)[:160], flush=True)


# ---- self-serve sign-up: /api/v1/partner/signup ------------------------------------------------------------------------
class CodeIn(BaseModel):
    email: str


class SignupIn(BaseModel):
    flow: str
    code: str
    kind: str
    name: str
    contact: str = ""
    phone: str
    email: str
    address: str = ""
    area: str = ""
    city: str
    pin: str = ""
    lat: float | None = None
    lng: float | None = None
    licence: str
    gstin: str = ""
    password: str
    accept: bool = False


LICENCE = {"pharmacy": "The drug licence number is needed.", "lab": "The NABL or clinical establishment registration number is needed.",
           "hospital": "The clinical establishment registration number is needed.", "clinic": "The clinical establishment registration number is needed.",
           "bloodbank": "The blood bank licence number is needed."}


def public_router():
    from .auth import get_flow, limit, new_flow, send_code
    pub = APIRouter(prefix="/api/v1")

    @pub.get("/partner/pricing")
    def pricing(db: Session = Depends(get_db, scope="function")):
        """What the website and the sign-up page show. No sign-in."""
        cfg = config(db)
        return {"daily": cfg["daily"], "hospital": cfg["hospital"], "branch": cfg["branch"], "commission": cfg["commission"],
                "gst": cfg["gst"], "gstIncluded": bool(cfg["gstIncluded"]),
                "offer": {"on": bool(cfg["offer"]), "trialDays": cfg["trialDays"], "zeroCommissionDays": cfg["zeroCommissionDays"]}}

    @pub.post("/partner/signup/code")
    def signup_code(body: CodeIn, request: Request, db: Session = Depends(get_db, scope="function")):
        # One network can carry many businesses: a salesperson signing up shops from one phone, an office's Wi-Fi, a
        # mobile carrier's shared address. send_code already caps each email (45 s apart, 6 an hour), so the address
        # limit only has to stop a flood.
        limit(request, "partner-signup-code", 30, 3600)
        email = body.email.strip().lower()
        if "@" not in email or "." not in email.split("@")[-1] or len(email) > 160:
            raise HTTPException(400, "Enter a working email address.")
        if db.scalar(select(PartnerUser.id).where(PartnerUser.email_ix == email_key(email))):
            raise HTTPException(409, "This email already has a partner sign-in. Sign in instead.")
        f = new_flow(db, "psignup", 30, data={"target": email})
        out = send_code(request, db, email, "email", "partner")
        return {"flow": f.id, "sentTo": email, **out}

    @pub.post("/partner/signup")
    def signup(body: SignupIn, request: Request, db: Session = Depends(get_db, scope="function")):
        limit(request, "partner-signup", 30, 3600)
        from . import passwords
        from .auth import FlowCode, verify_code
        from .security import hash_pw
        f = get_flow(db, body.flow, "psignup")
        email = (f.data or {}).get("target", "")
        if body.email.strip().lower() != email:
            raise HTTPException(400, "Use the email the code was sent to.")
        kind = body.kind if body.kind in KINDS else ""
        if not kind:
            raise HTTPException(400, "Choose what kind of business this is.")
        name, city = body.name.strip(), body.city.strip()
        digits = "".join(ch for ch in body.phone if ch.isdigit())
        if len(digits) == 12 and digits.startswith("91"):
            digits = digits[2:]
        elif len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]
        if len(name) < 3 or len(city) < 2 or len(digits) != 10 or digits[0] not in "6789":
            raise HTTPException(400, "Business name, city and a 10-digit mobile number are needed.")
        phone = "+91" + digits
        if not body.licence.strip():
            raise HTTPException(400, LICENCE[kind])
        if body.lat is None or body.lng is None or not (6 <= body.lat <= 37 and 68 <= body.lng <= 98):
            raise HTTPException(400, "Pin your business on the map, so families and our team can find the door.")
        if not body.accept:
            raise HTTPException(400, "Please accept the partner terms.")
        issues = passwords.check(body.password, body.contact or name, email, phone)
        if not issues and passwords.pwned(body.password):
            issues = ["This password has appeared in data breaches. Choose another."]
        if issues:
            raise HTTPException(400, issues[0])
        verify_code(db, email, "partner", FlowCode(flow=body.flow, code=body.code))
        if db.scalar(select(PartnerUser.id).where(PartnerUser.email_ix == email_key(email))):
            raise HTTPException(409, "This email already has a partner sign-in. Sign in instead.")
        cfg = config(db)
        s = Store(kind="hospital" if kind == "clinic" else kind, name=name[:120], address=body.address.strip()[:240], area=body.area.strip()[:80], city=city[:80], pin=body.pin.strip()[:12],
                  lat=body.lat, lng=body.lng, phone=phone[:24], licence=body.licence.strip()[:64], verified=False, active=True, owner_email=email,
                  notes=f"Signed up {datetime.now(IST):%d %b %Y}. GSTIN {body.gstin.strip().upper()[:20] or '—'}.",
                  home_collection=kind == "lab", delivery=kind == "pharmacy", rating=0, rating_n=0)
        if hasattr(s, "gstin"):
            s.gstin = body.gstin.strip().upper()[:20]
        if kind == "clinic":
            s.profile = {"clinic": True}
        db.add(s)
        db.flush()
        u = PartnerUser(store_id=s.id, email=email, name=(body.contact or name).strip()[:80], phone=phone[:20], role="owner", pw_hash=hash_pw(body.password), must_change=False)
        db.add(u)
        t = now()
        offer = bool(cfg["offer"])
        db.add(StorePlan(store_id=s.id, plan="daily", period="month", source="signup",
                         trial_until=t + int(cfg["trialDays"]) * DAY if offer and int(cfg["trialDays"]) else t + 14 * DAY,
                         commission_free_until=t + int(cfg["zeroCommissionDays"]) * DAY if offer and int(cfg["zeroCommissionDays"]) else None))
        # the partner team's queue: the licence is checked before families can see the store
        db.add(PartnerApplication(kind=s.kind, name=s.name, contact=u.name, email=email, phone=phone[:24],
                                  address=s.address, area=s.area, city=s.city, pin=s.pin, lat=s.lat, lng=s.lng, licence=s.licence, gstin=body.gstin.strip().upper()[:20],
                                  services=KIND_WORD[kind], note="Self-serve sign-up: working on a Pro trial, hidden from families until verified.",
                                  status="trial", store_id=s.id, ip=__import__("api.auth", fromlist=["client_ip"]).client_ip(request)[:48]))
        db.delete(f)
        _tell_team(f"[Admin] New partner sign-up · {s.name} ({KIND_WORD[kind]}, {s.city})",
                   f"{s.name} signed up and is on a Pro trial. Licence {s.licence}. Check it and verify the store in Admin › Partners › Applications.")
        return {"ok": True, "storeId": s.id, "email": email, "trialUntil": t + int(cfg["trialDays"]) * DAY if offer else t + 14 * DAY}

    return pub


# ---- admin side: /api/admin/saas ---------------------------------------------------------------------------------------------
def admin_router():
    from .admin import log, me as admin_me
    ar = APIRouter(prefix="/api/admin")

    def _owner_only(a: Admin) -> None:
        if (a.role or "owner") != "owner":
            raise HTTPException(403, "Only an owner admin can change prices or plans.")

    @ar.get("/saas")
    def overview(a: Admin = Depends(admin_me), db: Session = Depends(get_db, scope="function")):
        cfg = config(db)
        t = now()
        # partners only: our own hospital-bag shop is a Store too, and is not on a plan
        stores = db.scalars(select(Store).where(Store.active == True, Store.kind.in_(("pharmacy", "lab", "hospital", "bloodbank"))).order_by(Store.name)).all()  # noqa: E712
        rows = {r.store_id: r for r in db.scalars(select(StorePlan)).all()}
        out, counts, mrr = [], {"free": 0, "trial": 0, "active": 0, "grace": 0, "lapsed": 0}, 0
        for s in stores:
            r = rows.get(s.id)
            st = status_of(r, cfg, t)
            counts[st] = counts.get(st, 0) + 1
            if st == "active" and r:
                q = quote(cfg, price_kind(s), r.plan, r.period, r.branches)
                mrr += round(q["base"] / (12 if r.period == "year" else 1))
            out.append({"id": s.id, "name": s.name, "kind": s.kind, "priceKind": price_kind(s), "city": s.city, "area": s.area, "verified": bool(s.verified),
                        "plan": r.plan if r else ((s.profile or {}).get("plan") or "listed"), "period": r.period if r else "month", "branches": r.branches if r else 1,
                        "status": st, "trialUntil": r.trial_until if r else None, "paidUntil": r.paid_until if r else None,
                        "commission": commission(s, cfg, r, t), "agreed": s.commission_pct, "zeroUntil": (r.commission_free_until if r and (r.commission_free_until or 0) > t else None),
                        "cancelAtEnd": bool(r and r.cancel_at_end), "source": r.source if r else "existing", "requested": (s.profile or {}).get("planReq")})
        month0 = int(datetime.now(IST).replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp())
        invs = db.scalars(select(StoreInvoice).where(StoreInvoice.status != "void").order_by(StoreInvoice.t.desc()).limit(300)).all()
        names = {s.id: s.name for s in stores}
        collected = sum(i.base for i in invs if i.status == "paid" and (i.paid_at or 0) >= month0)
        from .launch import fair_use
        return {"config": cfg, "defaults": DEFAULT, "gateway": gateway(), "counts": counts, "fairUse": fair_use(), "mrr": mrr, "collectedThisMonth": collected,
                "pending": sum(1 for i in invs if i.status == "pending"), "stores": out,
                "invoices": [{**inv_json(i), "store": names.get(i.store_id, i.store_id), "storeId": i.store_id} for i in invs]}

    @ar.put("/saas/config")
    def set_config(body: ConfigIn, a: Admin = Depends(admin_me), db: Session = Depends(get_db, scope="function")):
        _owner_only(a)
        cfg = config(db)
        new = dict(cfg)
        for k in ("daily", "hospital", "branch"):
            v = getattr(body, k)
            if v is not None:
                m, y = int(v.get("month", cfg[k]["month"])), int(v.get("year", cfg[k]["year"]))
                if not (0 <= m <= 100000 and 0 <= y <= 1000000):
                    raise HTTPException(400, "Prices must be between ₹0 and ₹1,00,000 a month.")
                new[k] = {"month": m, "year": y}
        for k, (lo, hi) in NUM_KEYS.items():
            v = getattr(body, k)
            if v is not None:
                if not (lo <= v <= hi):
                    raise HTTPException(400, f"{k} must be between {lo} and {hi}.")
                new[k] = float(v) if k == "commission" else int(v)
        for k in ("gstIncluded", "offer"):
            v = getattr(body, k)
            if v is not None:
                new[k] = bool(v)
        row = db.get(Setting, "saas") or Setting(key="saas", value={})
        row.value = new
        flag_modified(row, "value")
        db.add(row)
        changed = [k for k in new if new[k] != cfg.get(k)]
        log(db, a.email, "saas.config " + ", ".join(f"{k}={new[k]}" for k in changed)[:400])
        return {"ok": True, "config": new}

    @ar.post("/saas/stores/{sid}")
    def set_store(sid: str, body: StoreIn, a: Admin = Depends(admin_me), db: Session = Depends(get_db, scope="function")):
        _owner_only(a)
        s = db.get(Store, sid)
        if not s:
            raise HTTPException(404)
        r = row_for(db, s)
        t = now()
        did = []
        if body.plan is not None:
            if body.plan not in PLANS:
                raise HTTPException(400, "Unknown plan.")
            r.plan, r.cancel_at_end = body.plan, False
            pr = dict(s.profile or {})
            pr["plan"] = body.plan
            pr.pop("planReq", None)
            s.profile = pr
            flag_modified(s, "profile")
            did.append(f"plan={body.plan}")
        if body.branches is not None:
            r.branches = body.branches
            did.append(f"branches={body.branches}")
        if body.extendTrialDays:
            if r.plan == "listed":
                r.plan = "daily"
            r.trial_until = max(t, r.trial_until or 0) + body.extendTrialDays * DAY
            did.append(f"trial+{body.extendTrialDays}d")
        if body.endTrial:
            r.trial_until = None
            did.append("trial ended")
        if body.clearCommission:
            s.commission_pct = None
            did.append("commission=platform")
        elif body.commission is not None:
            if not 0 <= body.commission <= 40:
                raise HTTPException(400, "A commission between 0 and 40% please.")
            s.commission_pct = float(body.commission)
            did.append(f"commission={body.commission}%")
        if body.zeroCommissionDays is not None:
            r.commission_free_until = t + body.zeroCommissionDays * DAY if body.zeroCommissionDays else None
            did.append(f"0% for {body.zeroCommissionDays}d")
        if body.note.strip():
            s.notes = ((s.notes or "") + f"\n[{datetime.now(IST):%d %b %Y}] {body.note.strip()[:300]}").strip()
        log(db, a.email, f"saas.store {sid} " + " ".join(did))
        return {"ok": True, "billing": state(db, s)}

    @ar.post("/saas/stores/{sid}/paid")
    def record_paid(sid: str, body: PaidIn, a: Admin = Depends(admin_me), db: Session = Depends(get_db, scope="function")):
        """A payment that arrived outside Razorpay (bank transfer, UPI, cheque): the invoice is issued and the plan runs on."""
        _owner_only(a)
        s = db.get(Store, sid)
        if not s:
            raise HTTPException(404)
        if body.plan not in ("daily", "group"):
            raise HTTPException(400, "Pro or Enterprise.")
        inv = db.get(StoreInvoice, body.invoice) if body.invoice else None
        if inv and (inv.store_id != sid or inv.status != "pending"):
            raise HTTPException(400, "That invoice is not waiting for payment.")
        if not inv:
            cfg = config(db)
            q = quote(cfg, price_kind(s), body.plan, body.period, body.branches)
            inv = StoreInvoice(store_id=sid, plan=body.plan, period="year" if body.period == "year" else "month",
                               branches=body.branches if body.plan == "group" else 1, base=q["base"], gst=q["gst"], total=q["total"])
            db.add(inv)
            db.flush()
        if body.total is not None and body.total != inv.total:
            g = int(config(db)["gst"] or 0)
            inv.total = int(body.total)
            inv.base = round(inv.total * 100 / (100 + g)) if g else inv.total
            inv.gst = inv.total - inv.base
        activate(db, s, inv, "manual", body.ref.strip(), a.email)
        log(db, a.email, f"saas.paid {sid} {inv.number} ₹{inv.total} {body.ref.strip()[:60]}")
        return {"ok": True, "invoice": inv_json(inv)}

    @ar.post("/saas/invoices/{iid}/void")
    def void(iid: str, a: Admin = Depends(admin_me), db: Session = Depends(get_db, scope="function")):
        _owner_only(a)
        inv = db.get(StoreInvoice, iid)
        if not inv or inv.status != "pending":
            raise HTTPException(400, "Only an unpaid invoice can be cancelled. A paid one needs a credit note.")
        inv.status = "void"
        log(db, a.email, f"saas.void {iid}")
        return {"ok": True}

    @ar.post("/saas/stores/{sid}/verify")
    def verify(sid: str, a: Admin = Depends(admin_me), db: Session = Depends(get_db, scope="function")):
        """Licence checked: the store becomes visible to families. The application row (self-serve) is closed with it."""
        s = db.get(Store, sid)
        if not s:
            raise HTTPException(404)
        s.verified = True
        for ap in db.scalars(select(PartnerApplication).where(PartnerApplication.store_id == sid, PartnerApplication.status == "trial")).all():
            ap.status, ap.decided_by, ap.decided_at = "approved", a.email, now()
        log(db, a.email, f"saas.verify {sid}")
        return {"ok": True}

    return ar


def lapse_pass(db: Session) -> int:
    """Daily: a store that asked to leave moves to Listed when its paid time ends. Returns how many moved."""
    t = now()
    n = 0
    for r in db.scalars(select(StorePlan).where(StorePlan.cancel_at_end == True, StorePlan.paid_until < t)).all():  # noqa: E712
        r.plan, r.cancel_at_end, r.trial_until = "listed", False, None
        s = db.get(Store, r.store_id)
        if s:
            pr = dict(s.profile or {})
            pr["plan"] = "listed"
            s.profile = pr
            flag_modified(s, "profile")
        n += 1
    return n

