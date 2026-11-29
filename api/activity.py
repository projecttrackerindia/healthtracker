"""Activity (r178): every bill, discount, cancel, stock change, order step and result at a partner store, with who and
when, in plain words. Owners and managers read it; nobody can edit or delete it."""
from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import PartnerUser, StoreEvent
from .partner import me

r = APIRouter(prefix="/api/partner")
KINDS = ("bill", "discount", "cancel", "stock", "purchase", "order", "lab", "clinic", "team", "plan")


def act(db: Session, u: PartnerUser | None, kind: str, text: str, ref: str = "", amount: float = 0, store_id: str = "") -> None:
    """Never raises: an activity line must not stop the work it records."""
    try:
        db.add(StoreEvent(store_id=store_id or (u.store_id if u else ""), user_id=u.id if u else "", who=(u.name or u.email or "")[:80] if u else "System",
                          kind=kind[:16], text=text[:240], ref=str(ref)[:40], amount=float(amount or 0)))
    except Exception as e:
        print("[activity] skipped:", str(e)[:120], flush=True)


@r.get("/activity")
def activity(day: str = "", who: str = "", kind: str = "", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    if u.role not in ("owner", "manager"):
        raise HTTPException(403, "Activity is for the owner and managers.")
    d = datetime.strptime(day, "%Y-%m-%d") if day else datetime.combine(date.today(), datetime.min.time())
    t0 = int(d.timestamp())
    q = select(StoreEvent).where(StoreEvent.store_id == u.store_id, StoreEvent.t >= t0, StoreEvent.t < t0 + 86400)
    if who:
        q = q.where(StoreEvent.user_id == who)
    if kind in KINDS:
        q = q.where(StoreEvent.kind == kind)
    rows = db.scalars(q.order_by(StoreEvent.t.desc()).limit(400)).all()
    people = db.scalars(select(PartnerUser).where(PartnerUser.store_id == u.store_id)).all()
    return {"events": [{"t": e.t, "who": e.who, "uid": e.user_id, "kind": e.kind, "text": e.text, "ref": e.ref, "amount": e.amount} for e in rows],
            "people": [{"id": p.id, "name": p.name or p.email} for p in people], "day": d.strftime("%Y-%m-%d")}
