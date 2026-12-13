"""Plan and branches (r178).

There is no partner subscription billing yet. This page says which plan the store is on, lets the owner ask for a
change (Urban Health confirms by phone before anything changes or is charged), and lists the other stores that
share this owner. Prices are set by Urban Health and come from configuration; when unset the page says so instead
of inventing a number.
"""
from __future__ import annotations

import os
import time
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from .fieldcrypt import email_key
from .db import get_db
from .models import CounterBill, PartnerUser, Store
from .partner import me

r = APIRouter(prefix="/api/partner")
PLANS = ("listed", "daily", "group")


def _price(p: str, db: Session | None = None, s: Store | None = None) -> int | None:
    """Monthly price, from the SaaS price list (api/saas.py). UH_PLAN_<P>_INR still overrides it for one environment."""
    v = os.environ.get(f"UH_PLAN_{p.upper()}_INR", "").strip()
    if v.isdigit():
        return int(v)
    if p == "listed":
        return 0
    if db is None or s is None:
        return None
    from .saas import config, price_for, price_kind
    cfg = config(db)
    return int(price_for(cfg, price_kind(s))["month"]) if p == "daily" else int(cfg["branch"]["month"])


class PlanIn(BaseModel):
    plan: str


@r.get("/plan")
def plan(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = db.get(Store, u.store_id)
    pr = s.profile or {}
    return {"plan": pr.get("plan") or "listed", "requested": pr.get("planReq"),
            "commission": __import__("api.saas", fromlist=["commission"]).commission(s), "prices": {p: _price(p, db, s) for p in PLANS}, "invoices": [],
            "owner": u.role == "owner"}


@r.post("/plan/request")
def plan_request(body: PlanIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    if u.role != "owner":
        raise HTTPException(403, "Only the owner can change the plan.")
    if body.plan not in PLANS:
        raise HTTPException(400, "Unknown plan.")
    s = db.get(Store, u.store_id)
    pr = dict(s.profile or {})
    if (pr.get("plan") or "listed") == body.plan:
        pr.pop("planReq", None)
    else:
        pr["planReq"] = {"plan": body.plan, "at": int(time.time()), "by": u.name or u.email}
        s.notes = ((s.notes or "") + f"\n[{datetime.now():%d %b %Y}] Plan change asked: {body.plan} by {u.name or u.email}").strip()
    s.profile = pr
    flag_modified(s, "profile")
    from .activity import act
    act(db, u, "plan", f"Asked to move to {body.plan}" if pr.get("planReq") else "Withdrew the plan change")
    db.commit()
    return {"requested": pr.get("planReq")}


@r.get("/branches")
def branches(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = db.get(Store, u.store_id)
    if u.role != "owner" or not (s.owner_email or "").strip():
        return {"branches": []}
    rows = db.scalars(select(Store).where(Store.owner_ix == email_key(s.owner_email.strip().lower()),
                                          Store.kind == s.kind).order_by(Store.name)).all()
    if len(rows) < 2:
        return {"branches": []}
    t0 = int(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    out = []
    for b in rows:
        n, tot = db.execute(select(func.count(CounterBill.id), func.coalesce(func.sum(CounterBill.total), 0))
                            .where(CounterBill.store_id == b.id, CounterBill.cancelled == False, CounterBill.t >= t0)).one()
        out.append({"id": b.id, "name": b.name, "area": b.area or b.city, "here": b.id == s.id,
                    "bills": int(n), "total": int(tot), "hours": (b.profile or {}).get("hours")})
    return {"branches": out}
