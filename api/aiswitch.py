"""AI off switches at every level (Urban Health, 11 Dec 2026).

Every AI call in the app goes through api/ai.py create() or create_stream(), and both ask check() first. AI runs
only when nothing above the person has switched it off:

    platform  (Urban Health admin)      → everyone, or one feature for everyone
    org       (a hospital, lab or shop) → all its staff, or one feature
    role      (doctors, front desk …)   → one role inside that organisation
    person    (a family member or a member of staff) → just them

Off at any level wins, and the answer says which level switched it off, so nobody is left guessing why the
assistant is quiet. No row means on. Callers already fall back to the rules-based readers when a call fails, so
switching AI off never stops anyone from working: reports are still read by rules, bills still get made.

Which feature a call belongs to is worked out from the request path, so a new AI call on an existing route is
covered without anyone remembering to tag it. Every change is logged with a hybrid post-quantum signature.
"""
from __future__ import annotations

import contextvars
import re
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db, session
from .models import AiSwitch, AiSwitchLog, PartnerUser, Store, now

FEATURES = {
    "ask": ("Health assistant", "Answers questions in the family app"),
    "reports": ("Report and prescription reading", "Reads uploaded reports, prescriptions and lab PDFs"),
    "insights": ("Health insights", "Spots trends across a family's results"),
    "medcheck": ("Medicine checks", "Checks a medicine list for clashes"),
    "food": ("Food photos", "Estimates calories from a meal photo"),
    "insurance": ("Insurance reading", "Reads policy cards and documents"),
    "consult": ("Doctor notes", "Drafts visit summaries and prescriptions for the doctor to check"),
    "invoices": ("Supplier invoices", "Reads a medical shop's purchase invoices"),
    "staff_ask": ("Staff assistant", "Answers staff questions in the partner portal"),
    "admin_ask": ("Admin assistant", "Answers questions in the Urban Health admin console"),
    "other": ("Everything else", "Any other AI use"),
}
ROUTES = [
    (r"/api/v1/ai/(ask|intent)", "ask"), (r"/api/v1/ai/analy", "reports"), (r"/api/v2/(uplink|people)", "reports"),
    (r"/api/v1/ai/insight", "insights"), (r"/api/v1/(proactive|insight)", "insights"), (r"/api/v1/ai/medcheck", "medcheck"),
    (r"/api/v2/food", "food"), (r"/api/v2/schemes", "insurance"), (r"/api/(v1|partner)/(consult|visit)", "consult"),
    (r"/api/partner/queue/[^/]+/(visit|rx|watch)", "consult"),
    (r"/api/partner/desk", "invoices"), (r"/api/partner/(ask|clinic/claims)", "staff_ask"), (r"/api/admin/console", "admin_ask"),
]
ROLES = {"owner": "Owner", "manager": "Manager", "doctor": "Doctors", "staff": "Front desk", "nurse": "Nurses",
         "pathologist": "Pathologists", "technician": "Technicians", "pharmacist": "Pharmacists", "delivery": "Delivery"}
LEVEL_WORDS = {"platform": "Urban Health has switched AI off", "org": "Your organisation has switched AI off",
               "role": "AI is switched off for your role", "person": "You have switched AI off"}

_REQ: contextvars.ContextVar[dict | None] = contextvars.ContextVar("uh_ai_req", default=None)
_CACHE: dict = {"t": 0.0, "rows": {}}
TTL = 5.0


class AiOff(RuntimeError):
    """Raised instead of calling a model. Its message is safe to show."""

    def __init__(self, level: str, feature: str):
        self.level, self.feature = level, feature
        super().__init__(f"{LEVEL_WORDS.get(level, 'AI is off')} ({FEATURES.get(feature, ('AI',))[0]}).")


class Middleware:
    """Pure ASGI: remembers the path and cookies of the request being served, for check() to read."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        cookies = {}
        for k, v in scope.get("headers") or []:
            if k == b"cookie":
                for part in v.decode("latin-1").split(";"):
                    if "=" in part:
                        a, b = part.split("=", 1)
                        cookies[a.strip()] = b.strip()
        tok = _REQ.set({"path": scope.get("path", ""), "cookies": cookies})
        try:
            await self.app(scope, receive, send)
        finally:
            _REQ.reset(tok)


def feature_for(path: str) -> str:
    for rx, f in ROUTES:
        if re.match(rx, path or ""):
            return f
    return "other"


def _rows() -> dict:
    """{(scope, scope_id, feature): on} for every switch that is OFF, refreshed every few seconds."""
    if time.monotonic() - _CACHE["t"] < TTL:
        return _CACHE["rows"]
    try:
        with session() as db:
            rows = {(x.scope, x.scope_id, x.feature): x.on for x in db.scalars(select(AiSwitch).where(AiSwitch.on == False)).all()}  # noqa: E712
    except Exception as e:  # no table yet (first start) — nothing is switched off
        print("[aiswitch] cannot read switches:", type(e).__name__, flush=True)
        rows = {}
    _CACHE.update(t=time.monotonic(), rows=rows)
    return rows


def forget() -> None:
    _CACHE["t"] = 0.0


def _who(req: dict) -> dict:
    """Store, role and person ids from the request's own cookies. Never raises."""
    who: dict = {}
    c = req.get("cookies") or {}
    try:
        from .partner import COOKIE as PC
        from .security import verify
        p = verify(c.get(PC))
        if p and p.get("k") == "partner":
            with session() as db:
                u = db.get(PartnerUser, p.get("id"))
                if u:
                    who.update(store=u.store_id, role=u.role, person="p:" + u.id)
    except Exception:
        pass
    if "person" not in who:
        try:
            from .auth import COOKIE as UC, tok_hash
            from .models import AuthSession
            t = c.get(UC)
            if t:
                with session() as db:
                    s = db.get(AuthSession, tok_hash(t))
                    if s and s.expires > now():
                        who["person"] = "u:" + s.user_id
        except Exception:
            pass
    return who


def blocked(feature: str, who: dict) -> str | None:
    """The level that switched this off, or None when AI may run."""
    rows = _rows()
    if not rows:
        return None
    off = lambda scope, sid: rows.get((scope, sid, "*")) is False or rows.get((scope, sid, feature)) is False  # noqa: E731
    if off("platform", ""):
        return "platform"
    st = who.get("store")
    if st and off("org", st):
        return "org"
    if st and who.get("role") and off("role", f"{st}:{who['role']}"):
        return "role"
    if who.get("person") and off("person", who["person"]):
        return "person"
    return None


def check() -> None:
    """Called by api/ai.py before every model call. Raises AiOff when any level has switched this off."""
    req = _REQ.get() or {}
    f = feature_for(req.get("path", ""))
    rows = _rows()
    if not rows:
        return
    lvl = blocked(f, _who(req) if req else {})
    if lvl:
        raise AiOff(lvl, f)


def allowed() -> bool:
    try:
        check()
        return True
    except AiOff:
        return False


# ------------------------------------------------------------------------------------------------ changing a switch
def set_switch(db: Session, scope: str, scope_id: str, feature: str, on: bool, by: str, reason: str = "") -> AiSwitch:
    if feature != "*" and feature not in FEATURES:
        raise HTTPException(400, "Unknown AI feature")
    x = db.scalar(select(AiSwitch).where(AiSwitch.scope == scope, AiSwitch.scope_id == scope_id, AiSwitch.feature == feature))
    if not x:
        x = AiSwitch(scope=scope, scope_id=scope_id, feature=feature)
        db.add(x)
    x.on, x.by, x.reason, x.at = bool(on), by[:160], (reason or "")[:300], now()
    from . import pqc
    rec = f"{scope}|{scope_id}|{feature}|{int(bool(on))}|{by}|{x.at}".encode()
    db.add(AiSwitchLog(scope=scope, scope_id=scope_id, feature=feature, on=bool(on), by=by[:160], reason=(reason or "")[:300], at=x.at,
                       sig=pqc.sign(rec, "ai-switch")))
    db.flush()
    forget()
    return x


def state(db: Session, scope: str, scope_id: str) -> dict:
    rows = db.scalars(select(AiSwitch).where(AiSwitch.scope == scope, AiSwitch.scope_id == scope_id)).all()
    m = {x.feature: x for x in rows}
    allx = m.get("*")
    return {"all": allx.on if allx else True, "by": allx.by if allx and not allx.on else "", "at": allx.at if allx else None,
            "features": {f: (m[f].on if f in m else True) for f in FEATURES}}


def log_rows(db: Session, scope: str | None = None, scope_id: str | None = None, limit: int = 30) -> list[dict]:
    from . import pqc
    q = select(AiSwitchLog).order_by(AiSwitchLog.at.desc()).limit(limit)
    if scope:
        q = q.where(AiSwitchLog.scope == scope)
    if scope_id is not None:
        q = q.where(AiSwitchLog.scope_id.like(scope_id + "%"))
    out = []
    for x in db.scalars(q).all():
        rec = f"{x.scope}|{x.scope_id}|{x.feature}|{int(bool(x.on))}|{x.by}|{x.at}".encode()
        out.append({"scope": x.scope, "id": x.scope_id, "feature": x.feature, "on": x.on, "by": x.by, "reason": x.reason, "at": x.at,
                    "signed": bool(x.sig) and pqc.verify(rec, x.sig)})
    return out


def features_json() -> list[dict]:
    return [{"id": k, "name": v[0], "about": v[1]} for k, v in FEATURES.items()]


class Flip(BaseModel):
    on: bool
    feature: str = Field("*", max_length=20)
    reason: str = Field("", max_length=300)


class RoleFlip(Flip):
    role: str = Field(..., max_length=16)


class PersonFlip(Flip):
    person: str = Field(..., max_length=40)        # partner user id


# ------------------------------------------------------------------------------------------------ routes
fr = APIRouter(prefix="/api/v1/ai")          # a family member, for themselves
pr = APIRouter(prefix="/api/partner/ai")     # a hospital, lab or shop
ar = APIRouter(prefix="/api/admin/ai")       # Urban Health admin


def _need_user(request: Request, db: Session = Depends(get_db, scope="function")):
    from .auth import need_user
    return need_user(request, db)


@fr.get("/switch")
def my_switch(request: Request, db: Session = Depends(get_db, scope="function")):
    u = _need_user(request, db)
    sid = "u:" + u.id
    return {"me": state(db, "person", sid), "features": features_json(), "platform": state(db, "platform", "")["all"]}


@fr.put("/switch")
def flip_mine(body: Flip, request: Request, db: Session = Depends(get_db, scope="function")):
    u = _need_user(request, db)
    set_switch(db, "person", "u:" + u.id, body.feature, body.on, "self:" + u.id, body.reason)
    db.commit()
    return my_switch(request, db)


def _pme(request: Request, db: Session = Depends(get_db, scope="function")) -> PartnerUser:
    from .partner import me
    return me(request, db)


def _owner(u: PartnerUser) -> None:
    if u.role not in ("owner", "manager"):
        raise HTTPException(403, "Only the owner or a manager changes AI for the organisation.")


@pr.get("")
def org_state(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_pme)):
    s = db.get(Store, u.store_id)
    staff = db.scalars(select(PartnerUser).where(PartnerUser.store_id == u.store_id, PartnerUser.active == True)).all()  # noqa: E712
    roles = sorted({p.role for p in staff} | {"owner", "staff"})
    out = {"org": state(db, "org", u.store_id), "platformOn": state(db, "platform", "")["all"], "features": features_json(),
           "me": state(db, "person", "p:" + u.id), "canChange": u.role in ("owner", "manager"), "store": s.name if s else ""}
    if u.role in ("owner", "manager"):
        out["roles"] = [{"role": r, "name": ROLES.get(r, r.title()), "on": state(db, "role", f"{u.store_id}:{r}")["all"],
                         "people": sum(1 for p in staff if p.role == r)} for r in roles]
        out["people"] = [{"id": p.id, "name": p.name or p.email, "role": p.role, "on": state(db, "person", "p:" + p.id)["all"]} for p in staff]
        mine = {"p:" + p.id for p in staff}
        out["log"] = [x for x in log_rows(db, limit=80)
                      if x["id"] == u.store_id or x["id"].startswith(u.store_id + ":") or x["id"] in mine][:20]
    return out


@pr.put("")
def org_flip(body: Flip, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_pme)):
    _owner(u)
    set_switch(db, "org", u.store_id, body.feature, body.on, f"{u.name or u.email} ({u.role})", body.reason)
    db.commit()
    return org_state(db, u)


@pr.put("/role")
def role_flip(body: RoleFlip, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_pme)):
    _owner(u)
    if not re.fullmatch(r"[a-z]{3,16}", body.role):
        raise HTTPException(400, "Unknown role")
    set_switch(db, "role", f"{u.store_id}:{body.role}", body.feature, body.on, f"{u.name or u.email} ({u.role})", body.reason)
    db.commit()
    return org_state(db, u)


@pr.put("/person")
def person_flip(body: PersonFlip, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_pme)):
    if body.person != u.id:
        _owner(u)
    p = db.get(PartnerUser, body.person)
    if not p or p.store_id != u.store_id:
        raise HTTPException(404, "Not someone in your organisation")
    set_switch(db, "person", "p:" + p.id, body.feature, body.on, f"{u.name or u.email} ({u.role})", body.reason)
    db.commit()
    return org_state(db, u)


def _admin(request: Request, db: Session = Depends(get_db, scope="function")):
    from .admin import me
    return me(request, db)


@ar.get("")
def platform_state(db: Session = Depends(get_db, scope="function"), a=Depends(_admin)):
    orgs = db.scalars(select(Store).where(Store.active == True).order_by(Store.name).limit(500)).all()  # noqa: E712
    off = {x.scope_id for x in db.scalars(select(AiSwitch).where(AiSwitch.scope == "org", AiSwitch.feature == "*", AiSwitch.on == False)).all()}  # noqa: E712
    from . import pqc
    return {"platform": state(db, "platform", ""), "features": features_json(),
            "orgs": [{"id": s.id, "name": s.name, "kind": s.kind, "city": s.city or "", "on": s.id not in off} for s in orgs],
            "log": log_rows(db, limit=30), "crypto": pqc.public_info()}


@ar.put("")
def platform_flip(body: Flip, db: Session = Depends(get_db, scope="function"), a=Depends(_admin)):
    if a.role != "owner":
        raise HTTPException(403, "Only the owner switches AI for the whole platform.")
    set_switch(db, "platform", "", body.feature, body.on, a.email, body.reason)
    from .admin import log
    log(db, a.email, "ai switch", f"platform {body.feature} {'on' if body.on else 'off'} {body.reason}")
    db.commit()
    return platform_state(db, a)


@ar.put("/org/{sid}")
def admin_org_flip(sid: str, body: Flip, db: Session = Depends(get_db, scope="function"), a=Depends(_admin)):
    if not db.get(Store, sid):
        raise HTTPException(404, "No such partner")
    set_switch(db, "org", sid, body.feature, body.on, a.email, body.reason)
    from .admin import log
    log(db, a.email, "ai switch", f"org {sid} {body.feature} {'on' if body.on else 'off'}")
    db.commit()
    return platform_state(db, a)
