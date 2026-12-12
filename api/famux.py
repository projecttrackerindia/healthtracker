"""Family app helpers for Home: the guided first-time setup and the urgent items in the Today feed.

* ``/api/v2/me/setup``: three steps after a new account is made (add family, first lab report, first medicine). A step
  is done when the records say so (another person in the family or an invite out, a report, a medicine); skipping a
  step, hiding the card and the one-time celebration are remembered per account, so every phone agrees.
* ``/api/v2/today/alerts``: what must be on top of Home right now and is not already in the app's own data: an SOS that
  someone in this family has open, and, when the signed-in person is a blood donor, an open request near them that
  their group can answer. Nothing here is visible to another family or to a partner.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import csrf, need_user
from .db import get_db
from .models import HealthRecord, HouseholdInvite, Person, User, UserSetup, now

r = APIRouter(prefix="/api/v2", dependencies=[Depends(csrf)])
STEPS = ("family", "report", "med")
NEW_DAYS = 30   # the Home card offers the setup to accounts this young without being asked


def _writable(db: Session, u: User) -> list[Person]:
    from .people import access
    if not u.household_id:
        return []
    return [p for p in db.scalars(select(Person).where(Person.household_id == u.household_id, Person.removed.is_(None)))
            if access(db, u, p).writer]


def setup_state(db: Session, u: User) -> dict:
    """Where this account is in the first-time setup. ``open`` is true while there is a step left and the card is not hidden."""
    row = db.get(UserSetup, u.id)
    d = dict(row.data or {}) if row else {}
    skipped = [s for s in d.get("skipped") or [] if s in STEPS]
    people = db.scalars(select(Person.id).where(Person.household_id == u.household_id, Person.removed.is_(None))).all() if u.household_id else []
    invites = db.scalar(select(HouseholdInvite.token).where(HouseholdInvite.household_id == u.household_id,
                                                         HouseholdInvite.used_by.is_not(None) | (HouseholdInvite.expires > now())).limit(1)) if u.household_id else None
    mine = [p.id for p in _writable(db, u)]
    kinds = set(db.scalars(select(HealthRecord.kind).where(HealthRecord.person_id.in_(mine), HealthRecord.kind.in_(("report", "med"))).distinct()).all()) if mine else set()
    done = {"family": len(people) > 1 or bool(invites), "report": "report" in kinds, "med": "med" in kinds}
    steps = [{"key": k, "done": done[k], "skipped": (k in skipped) and not done[k]} for k in STEPS]
    left = [s for s in steps if not s["done"] and not s["skipped"]]
    complete = not left
    return {"steps": steps, "done": sum(1 for s in steps if s["done"]), "total": len(STEPS), "complete": complete,
            "allDone": all(s["done"] for s in steps), "dismissed": d.get("dismissed") or 0, "celebrated": d.get("celebrated") or 0,
            "started": d.get("started") or 0, "open": not complete and not d.get("dismissed"), "next": left[0]["key"] if left else "",
            "new": bool(u.created and u.created > now() - NEW_DAYS * 86400)}


class SetupIn(BaseModel):
    skip: list[str] = Field(default_factory=list)
    unskip: list[str] = Field(default_factory=list)
    dismiss: bool | None = None
    celebrated: bool | None = None
    started: bool | None = None
    restart: bool = False


@r.get("/me/setup")
def get_setup(u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    return setup_state(db, u)


@r.put("/me/setup")
def put_setup(body: SetupIn, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    row = db.get(UserSetup, u.id)
    if not row:
        row = UserSetup(user_id=u.id, data={})
        db.add(row)
    d = dict(row.data or {})
    sk = [s for s in d.get("skipped") or [] if s in STEPS]
    if body.restart:   # "Set up again" from Home: show the steps that are not done yet
        sk, d["dismissed"] = [], 0
    for s in body.skip:
        if s in STEPS and s not in sk:
            sk.append(s)
    sk = [s for s in sk if s not in body.unskip]
    d["skipped"] = sk
    if body.dismiss is not None:
        d["dismissed"] = now() if body.dismiss else 0
    if body.celebrated:
        d["celebrated"] = d.get("celebrated") or now()
    if body.started:
        d["started"] = d.get("started") or now()
    row.data, row.updated = d, now()
    db.commit()
    return setup_state(db, u)


def _sos(db: Session, u: User) -> list[dict]:
    """Open SOS alerts in this family from the last 12 hours. The family is told the moment SOS is pressed anyway;
    this keeps it on top of Home until it ends."""
    from .models import SosAlert
    if not u.household_id:
        return []
    rows = db.scalars(select(SosAlert).where(SosAlert.household_id == u.household_id, SosAlert.active == True,  # noqa: E712
                                             SosAlert.created > now() - 12 * 3600).order_by(SosAlert.created.desc()).limit(3)).all()
    me = db.scalar(select(Person.id).where(Person.owner_user == u.id, Person.removed.is_(None)))
    return [{"id": a.id, "member": a.member_id, "name": a.name, "self": bool(me and a.member_id == me), "since": a.created,
             "url": f"/sos/{a.token}", "located": a.lat is not None} for a in rows]


def _blood(db: Session, u: User) -> list[dict]:
    """Open blood requests a donor in this account can answer: their own donor profile only, within their radius,
    compatible with their group, not paused and not already declined."""
    import time as _t

    from .blood import compatible, km
    from .models import BloodRequest, Donor, DonorResponse
    if not u.household_id:
        return []
    me = db.scalar(select(Person.id).where(Person.owner_user == u.id, Person.removed.is_(None)))
    if not me:
        return []
    d = db.scalar(select(Donor).where(Donor.household_id == u.household_id, Donor.member_id == me, Donor.active == True))  # noqa: E712
    if not d or d.lat is None or d.lng is None or (d.paused_until or "") > _t.strftime("%Y-%m-%d"):
        return []
    said = {x.request_id: x.status for x in db.scalars(select(DonorResponse).where(DonorResponse.household_id == u.household_id)).all()}
    out = []
    for q in db.scalars(select(BloodRequest).where(BloodRequest.status == "open", BloodRequest.expires > now()).order_by(BloodRequest.created.desc()).limit(200)):
        dist = km(d.lat, d.lng, q.lat, q.lng)
        if dist > (d.radius_km or 15) or not compatible(d.group, q.group, q.component) or said.get(q.id) in ("declined", "withdrawn"):
            continue
        out.append({"id": q.id, "hospital": q.hospital, "group": q.group, "units": q.units, "urgency": q.urgency, "km": round(dist, 1),
                    "mine": said.get(q.id) or ""})
    out.sort(key=lambda x: (x["urgency"] != "now", x["km"]))
    return out[:2]


@r.get("/today/alerts")
def today_alerts(u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    try:
        blood = _blood(db, u)
    except Exception as e:   # the feed must still draw if the donor tables are unavailable
        print("[today] blood:", str(e)[:120], flush=True)
        blood = []
    return {"sos": _sos(db, u), "blood": blood, "setup": setup_state(db, u), "t": now()}
