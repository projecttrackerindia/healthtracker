"""The business dashboard (Admin › Overview › Business): sign-ups, active people, orders, money, partner speed,
cancellations, refunds and where people drop off — for any date range, as numbers, small charts and a CSV.

Every figure is counted from the tables the app already keeps. Where the app does not record something, the
answer says "not tracked yet" and why, instead of estimating it. Families appear only as counts: nothing here
names or identifies anybody, and no health record is read (a report is counted, never opened)."""
from __future__ import annotations

import csv
import datetime as _dt
import io
import statistics

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .admin import log, me as admin_me
from .db import get_db
from .models import Admin, Appointment, Household, Order, PartnerApplication, SecurityEvent, Store, now

r = APIRouter(prefix="/api/admin/business")
IST = _dt.timezone(_dt.timedelta(hours=5, minutes=30))

OPEN = ("placed", "confirmed", "assigned", "en_route", "arrived", "checking", "packing", "out", "collected", "processing")
DONE = ("delivered", "ready", "completed")
BACK = ("return_requested", "returned", "refunded")
GROUP = {**{s: "open" for s in OPEN}, **{s: "done" for s in DONE}, "cancelled": "cancelled", **{s: "returned" for s in BACK}}
KINDS = ("lab", "medicine")


def _day(t: int) -> str:
    return _dt.datetime.fromtimestamp(t, IST).strftime("%Y-%m-%d")


def window(rng: str, frm: str = "", to: str = "") -> tuple[int, int, str]:
    """[lo, hi) in epoch seconds on India's calendar, and a label. Custom ranges are whole days, at most a year."""
    today = _dt.datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    if rng == "custom":
        try:
            a = _dt.datetime.strptime(frm, "%Y-%m-%d").replace(tzinfo=IST)
            b = _dt.datetime.strptime(to, "%Y-%m-%d").replace(tzinfo=IST) + _dt.timedelta(days=1)
        except ValueError:
            raise HTTPException(400, "Dates as YYYY-MM-DD, please.")
        if b <= a:
            raise HTTPException(400, "The end date is before the start date.")
        if (b - a).days > 366:
            raise HTTPException(400, "Pick a range of a year or less.")
        return int(a.timestamp()), int(b.timestamp()), f"{a:%d %b %Y} – {(b - _dt.timedelta(days=1)):%d %b %Y}"
    n = {"today": 1, "7d": 7, "30d": 30, "90d": 90}.get(rng)
    if not n:
        raise HTTPException(400, "range is today, 7d, 30d, 90d or custom")
    lo = today - _dt.timedelta(days=n - 1)
    return int(lo.timestamp()), int((today + _dt.timedelta(days=1)).timestamp()), "Today" if n == 1 else f"Last {n} days"


def _days(lo: int, hi: int) -> list[str]:
    out, t = [], lo
    while t < hi:
        out.append(_day(t))
        t += 86400
    return out


def _stat(xs: list[float]) -> dict:
    xs = sorted(x for x in xs if x is not None and x >= 0)
    if not xs:
        return {"n": 0, "median": None, "p90": None}
    return {"n": len(xs), "median": round(statistics.median(xs), 1), "p90": round(xs[min(len(xs) - 1, int(len(xs) * 0.9))], 1)}


def _at(o: Order, step: str) -> int | None:
    return next((int(x.get("t") or 0) for x in (o.timeline or []) if x.get("s") == step), None)


def compute(db: Session, lo: int, hi: int) -> dict:
    from .network import fee_for
    t = now()
    days = _days(lo, hi)
    weekly = len(days) > 62
    key = (lambda d: (_dt.date.fromisoformat(d) - _dt.timedelta(days=_dt.date.fromisoformat(d).weekday())).isoformat()) if weekly else (lambda d: d)
    buckets = list(dict.fromkeys(key(d) for d in days))
    series = {b: {"families": 0, "partners": 0, "applications": 0, "lab": 0, "medicine": 0, "visits": 0, "gmv": 0, "cancelled": 0, "active": 0} for b in buckets}

    def bump(ts: int | None, k: str, n: int = 1):
        if ts and lo <= ts < hi:
            b = key(_day(ts))
            if b in series:
                series[b][k] += n

    # ---- sign-ups
    fams = db.scalars(select(Household.created).where(Household.created >= lo, Household.created < hi)).all()
    for c in fams:
        bump(c, "families")
    stores = db.scalars(select(Store).where(Store.created >= lo, Store.created < hi, Store.kind != "shop")).all()
    for s in stores:
        bump(s.created, "partners")
    apps = db.scalars(select(PartnerApplication).where(PartnerApplication.created >= lo, PartnerApplication.created < hi, PartnerApplication.status != "trial")).all()
    for a in apps:
        bump(a.created, "applications")
    by_kind = {}
    for s in stores:
        by_kind[s.kind] = by_kind.get(s.kind, 0) + 1

    # ---- active people: a sign-in is the only per-person activity the app records with a date
    ev = db.execute(select(SecurityEvent.user_id, SecurityEvent.t).where(SecurityEvent.t >= lo, SecurityEvent.t < hi,
                                                                         SecurityEvent.kind.like("signin:%"), SecurityEvent.user_id != "")).all()
    per: dict[str, set] = {}
    for uid, ts in ev:
        per.setdefault(key(_day(ts)), set()).add(uid)
    for b, ids in per.items():
        if b in series:
            series[b]["active"] = len(ids)
    ends_now = hi >= t - 60
    seen = db.scalar(select(func.count(Household.id)).where(Household.last_seen >= lo)) if ends_now else None

    # ---- orders
    orders = db.scalars(select(Order).where(Order.created >= lo, Order.created < hi)).all()
    status = {k: {"open": 0, "done": 0, "cancelled": 0, "returned": 0, "total": 0} for k in KINDS + ("other",)}
    gmv = booked = commission = refunds_amt = 0
    refunds_n = 0
    cancel = {"family": 0, "partner": 0}
    reasons: dict[str, int] = {}
    accept = {k: [] for k in KINDS}
    tat_h, deliver_min, visit_ontime = [], [], []
    # every step is one a booking must pass (a walk-in has no technician, so "assigned" is not a step here)
    flow = {"lab": {"Booked": 0, "Accepted by the lab": 0, "Sample collected": 0, "Report sent": 0},
            "medicine": {"Ordered": 0, "Accepted by the pharmacy": 0, "Packed": 0, "Out for delivery": 0, "Delivered": 0}}
    stores_by = {s.id: s for s in db.scalars(select(Store).where(Store.id.in_({o.store_id for o in orders}))).all()} if orders else {}
    for o in orders:
        k = o.kind if o.kind in KINDS else "other"
        g = GROUP.get(o.status, "open")
        status[k][g] += 1
        status[k]["total"] += 1
        if o.kind in KINDS:
            bump(o.created, o.kind)
        if o.status != "cancelled":
            booked += o.total or 0
        if o.status in DONE:
            gmv += o.total or 0
            bump(o.created, "gmv", o.total or 0)
            commission += (o.total or 0) * fee_for(stores_by.get(o.store_id)) / 100
        if o.status == "refunded":
            refunds_n += 1
            refunds_amt += o.total or 0
        if o.status == "cancelled":
            bump(o.created, "cancelled")
            c = next((x for x in reversed(o.timeline or []) if x.get("s") == "cancelled"), {}) or {}
            cancel["partner" if c.get("by") else "family"] += 1
            why = str(c.get("reason") or c.get("note") or "").strip()[:60]
            if why:
                reasons[why] = reasons.get(why, 0) + 1
        if o.kind in KINDS and o.accepted_at and o.accepted_at >= (o.created or 0):
            accept[o.kind].append((o.accepted_at - o.created) / 60)
        if o.kind == "lab":
            col, rep = _at(o, "collected"), _at(o, "ready") or _at(o, "report_uploaded")
            if col and rep and rep >= col:
                tat_h.append((rep - col) / 3600)
            f = flow["lab"]
            f["Booked"] += 1
            if o.accepted_at or o.status not in ("placed", "cancelled"):
                f["Accepted by the lab"] += 1
            if col or o.status in ("collected", "processing", "ready"):
                f["Sample collected"] += 1
            if rep or o.status == "ready":
                f["Report sent"] += 1
        elif o.kind == "medicine":
            if o.done_at and o.status == "delivered":
                deliver_min.append((o.done_at - o.created) / 60)
            f = flow["medicine"]
            f["Ordered"] += 1
            if o.accepted_at or o.status not in ("placed", "cancelled"):
                f["Accepted by the pharmacy"] += 1
            if o.pack or _at(o, "packing") or o.status in ("packing", "out", "delivered", "return_requested", "returned", "refunded"):
                f["Packed"] += 1
            if _at(o, "out") or o.status in ("out", "delivered", "return_requested", "returned", "refunded"):
                f["Out for delivery"] += 1
            if o.status in ("delivered", "return_requested", "returned", "refunded"):
                f["Delivered"] += 1

    # ---- doctor visits (hospital OP bookings)
    ap = db.scalars(select(Appointment).where(Appointment.created >= lo, Appointment.created < hi)).all()
    vstat: dict[str, int] = {}
    vgmv = vref = 0
    for a in ap:
        vstat[a.status] = vstat.get(a.status, 0) + 1
        bump(a.created, "visits")
        if a.pay == "paid" and a.status not in ("cancelled", "declined"):
            vgmv += a.fee or 0
            bump(a.created, "gmv", a.fee or 0)
        if a.refund:
            vref += a.refund
    vcancel = vstat.get("cancelled", 0) + vstat.get("declined", 0)

    # ---- partner software revenue (SaaS invoices paid in the range)
    try:
        from .models import StoreInvoice
        saas = db.scalars(select(StoreInvoice).where(StoreInvoice.status == "paid", StoreInvoice.paid_at >= lo, StoreInvoice.paid_at < hi)).all()
        saas_rev = sum(i.base or 0 for i in saas)
    except Exception:   # noqa: BLE001 — table absent in an old database
        saas, saas_rev = [], 0

    # ---- funnel: people who joined in the range, followed to today
    from .models import HealthRecord, Person
    cohort = list(db.scalars(select(Household.id).where(Household.created >= lo, Household.created < hi)).all())
    with_report = with_order = with_done = 0
    if cohort:
        hs = set(cohort)
        pids = dict(db.execute(select(Person.id, Person.household_id).where(Person.household_id.in_(hs))).all())
        rep_h = {pids[p] for p in db.scalars(select(HealthRecord.person_id).where(HealthRecord.kind == "report", HealthRecord.person_id.in_(set(pids)))).all() if p in pids} if pids else set()
        ord_rows = db.execute(select(Order.household_id, Order.status).where(Order.household_id.in_(hs))).all()
        ord_h = {h for h, _ in ord_rows}
        done_h = {h for h, s in ord_rows if s in DONE}
        with_report, with_order, with_done = len(rep_h), len(ord_h), len(done_h)
        with_both = len(rep_h & ord_h)
    else:
        with_both = 0
    from .models import UsageDay
    scr = dict(db.execute(select(UsageDay.screen, func.sum(UsageDay.n)).where(UsageDay.day >= _day(lo), UsageDay.day <= _day(hi - 1)).group_by(UsageDay.screen)).all())

    kinds_total = sum(status[k]["total"] for k in KINDS)
    kinds_cancel = sum(status[k]["cancelled"] for k in KINDS)
    out = {
        "from": _day(lo), "to": _day(hi - 1), "bucket": "week" if weekly else "day",
        "signups": {"families": len(fams), "partners": len(stores), "partnersByKind": by_kind, "applications": len(apps)},
        "active": {"signedIn": len({u for u, _ in ev}), "familiesSeen": seen,
                   "familiesSeenNote": None if ends_now else "Only the last time each family opened the app is kept, so this is known only for ranges that end today."},
        "orders": status, "visits": {"byStatus": vstat, "total": len(ap)},
        "money": {"gmv": gmv + vgmv, "gmvOrders": gmv, "gmvVisits": vgmv, "booked": booked, "commission": round(commission),
                  "commissionNote": "Completed orders at each partner's current commission rate.",
                  "saas": saas_rev, "saasInvoices": len(saas), "revenue": round(commission) + saas_rev},
        "speed": {"acceptLabMin": _stat(accept["lab"]), "acceptMedicineMin": _stat(accept["medicine"]), "reportHours": _stat(tat_h),
                  "deliveryMin": _stat(deliver_min)},
        "cancellations": {"orders": kinds_cancel, "rate": round(100 * kinds_cancel / kinds_total, 1) if kinds_total else None,
                          "byFamily": cancel["family"], "byPartner": cancel["partner"], "visits": vcancel,
                          "reasons": [{"reason": k, "n": v} for k, v in sorted(reasons.items(), key=lambda kv: -kv[1])[:6]]},
        "refunds": {"orders": refunds_n, "orderAmount": refunds_amt, "visitAmount": vref, "returnsOpen": sum(1 for o in orders if o.status == "return_requested")},
        "funnel": {"steps": [{"name": "Joined", "n": len(cohort)}, {"name": "Added a first report", "n": with_report},
                             {"name": "Placed a first order", "n": with_order}, {"name": "Order completed", "n": with_done}],
                   "reportAndOrder": with_both,
                   "note": "Families who joined in this range, followed to today. A report counts when one is saved to the family's records; it is counted, never opened."},
        "flow": {k: [{"name": n, "n": v} for n, v in f.items()] for k, f in flow.items()},
        "screens": [{"name": n, "n": int(scr.get(s, 0))} for n, s in (("Opened lab tests", "book-a-home-test"), ("Compared labs", "choose-a-lab"), ("Reached checkout", "confirm-booking"))],
        "series": [{"bucket": b, **v} for b, v in series.items()],
        "notTracked": [
            {"metric": "Hospital visit confirmation time", "why": "A visit keeps its current status but not when it was confirmed."},
            {"metric": "Daily active families", "why": "Only each family's last visit is kept; sign-ins (above) are the dated signal."},
            {"metric": "App installs and store listing views", "why": "No analytics or tracking SDKs are used."},
            {"metric": "Medicine order drop-off before checkout", "why": "Screen counts exist for the lab booking pages only."},
        ],
    }
    return out


@r.get("")
def business(range: str = "7d", frm: str = "", to: str = "", format: str = "json",  # noqa: A002 — the query names the page uses
             a: Admin = Depends(admin_me), db: Session = Depends(get_db, scope="function")):
    lo, hi, label = window(range, frm, to)
    d = compute(db, lo, hi)
    d["label"] = label
    if format != "csv":
        return d
    log(db, a.email, "business.export", f"{d['from']}..{d['to']}")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Urban Health business dashboard", label, f"{d['from']} to {d['to']}"])
    w.writerow([])
    w.writerow(["section", "metric", "value"])
    rows = [("signups", "families", d["signups"]["families"]), ("signups", "partner stores", d["signups"]["partners"]),
            ("signups", "partner applications", d["signups"]["applications"]), ("active", "people who signed in", d["active"]["signedIn"]),
            ("active", "families who opened the app", d["active"]["familiesSeen"] if d["active"]["familiesSeen"] is not None else "not tracked for this range")]
    for k, v in d["orders"].items():
        for g, n in v.items():
            rows.append((f"orders {k}", g, n))
    for s_, n in d["visits"]["byStatus"].items():
        rows.append(("visits", s_, n))
    for k_, v in d["money"].items():
        if not k_.endswith("Note"):
            rows.append(("money (INR)", k_, v))
    for k_, v in d["speed"].items():
        rows.append(("speed", k_ + " median", v["median"] if v["median"] is not None else "no data"))
        rows.append(("speed", k_ + " p90", v["p90"] if v["p90"] is not None else "no data"))
        rows.append(("speed", k_ + " count", v["n"]))
    for k_ in ("orders", "rate", "byFamily", "byPartner", "visits"):
        rows.append(("cancellations", k_, d["cancellations"][k_] if d["cancellations"][k_] is not None else "no data"))
    for k_, v in d["refunds"].items():
        rows.append(("refunds", k_, v))
    for x in d["funnel"]["steps"]:
        rows.append(("funnel", x["name"], x["n"]))
    for k_, steps in d["flow"].items():
        for x in steps:
            rows.append((f"order flow {k_}", x["name"], x["n"]))
    for x in d["notTracked"]:
        rows.append(("not tracked yet", x["metric"], x["why"]))
    w.writerows(rows)
    w.writerow([])
    cols = ["families", "partners", "applications", "active", "lab", "medicine", "visits", "gmv", "cancelled"]
    w.writerow([d["bucket"]] + cols)
    for x in d["series"]:
        w.writerow([x["bucket"]] + [x[c] for c in cols])
    name = f"urbanhealth-business-{d['from']}-to-{d['to']}.csv"
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "private, no-store"})
