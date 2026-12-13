"""The lab desk (r178): walk-in registration and sample labels, result entry against the lab's own ranges,
critical values that must reach the doctor before a report is signed, and daily quality control.

Ranges: a lab prints its own reference ranges. DEFAULTS below are common adult starting values, shown to the lab
as "starting values — check against your kit" until it saves its own (LabRange). Nothing is diagnosed here:
a value is in range, high, low or critical against the lab's limits, and the pathologist signs.

Quality control uses the Westgard rules on each control level: 1-2s warns; 1-3s, 2-2s, R-4s, 4-1s and 10x reject.
While an analyte's latest control is rejected, its patient results are held and the report cannot be signed.
"""
from __future__ import annotations

import io
import json
import time
import types
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .fieldcrypt import blind, phone_key
from .db import get_db
from .models import (LabDevice, LabQC, LabQCTarget, LabRange, LabTest, LabVisit, Order, PartnerUser, Store, User, now)
from .partner import me

r = APIRouter(prefix="/api/partner/lab")
SIGNERS = ("owner", "manager", "doctor", "pathologist")

# analyte: (name, unit, lo, hi, lo_f, hi_f, crit_lo, crit_hi, decimals)
DEFAULTS: dict[str, tuple] = {
    "hb": ("Haemoglobin", "g/dL", 13.0, 17.0, 12.0, 15.0, 7.0, 20.0, 1),
    "wbc": ("Total WBC count", "/cumm", 4000, 11000, None, None, 2000, 30000, 0),
    "plt": ("Platelet count", "/cumm", 150000, 410000, None, None, 20000, 1000000, 0),
    "rbc": ("RBC count", "million/cumm", 4.5, 5.5, 3.8, 4.8, None, None, 2),
    "pcv": ("PCV", "%", 40, 50, 36, 46, None, None, 1),
    "glu_f": ("Fasting glucose", "mg/dL", 70, 99, None, None, 40, 450, 0),
    "glu_pp": ("Post-meal glucose", "mg/dL", None, 139, None, None, 40, 450, 0),
    "hba1c": ("HbA1c", "%", None, 5.6, None, None, None, None, 1),
    "tc": ("Total cholesterol", "mg/dL", None, 199, None, None, None, None, 0),
    "ldl": ("LDL cholesterol", "mg/dL", None, 99, None, None, None, None, 0),
    "hdl": ("HDL cholesterol", "mg/dL", 40, None, None, None, None, None, 0),
    "tg": ("Triglycerides", "mg/dL", None, 149, None, None, None, 1000, 0),
    "alt": ("ALT (SGPT)", "U/L", None, 40, None, None, None, 1000, 0),
    "ast": ("AST (SGOT)", "U/L", None, 40, None, None, None, 1000, 0),
    "alp": ("Alkaline phosphatase", "U/L", 44, 147, None, None, None, None, 0),
    "bili": ("Total bilirubin", "mg/dL", 0.3, 1.2, None, None, None, 15, 1),
    "alb": ("Albumin", "g/dL", 3.5, 5.2, None, None, None, None, 1),
    "creat": ("Creatinine", "mg/dL", 0.7, 1.3, 0.6, 1.1, None, 7.0, 2),
    "urea": ("Urea", "mg/dL", 15, 40, None, None, None, 200, 0),
    "uric": ("Uric acid", "mg/dL", 3.4, 7.0, 2.4, 6.0, None, None, 1),
    "na": ("Sodium", "mmol/L", 136, 145, None, None, 120, 160, 0),
    "k": ("Potassium", "mmol/L", 3.5, 5.1, None, None, 2.8, 6.0, 1),
    "tsh": ("TSH", "µIU/mL", 0.27, 4.2, None, None, None, None, 2),
    "t3": ("T3", "ng/mL", 0.8, 2.0, None, None, None, None, 2),
    "t4": ("T4", "µg/dL", 5.1, 14.1, None, None, None, None, 1),
    "vitd": ("Vitamin D (25-OH)", "ng/mL", 30, 100, None, None, None, None, 1),
    "b12": ("Vitamin B12", "pg/mL", 211, 911, None, None, None, None, 0),
    "crp": ("CRP", "mg/L", None, 5, None, None, None, None, 1),
    "esr": ("ESR", "mm/hr", None, 20, None, None, None, None, 0),
}
PANELS = {"cbc": ["hb", "wbc", "plt", "rbc", "pcv"], "lipid": ["tc", "ldl", "hdl", "tg"], "lft": ["bili", "alt", "ast", "alp", "alb"],
          "kft": ["creat", "urea", "uric", "na", "k"], "thy": ["t3", "t4", "tsh"]}
TUBE = {"EDTA": ("Purple · EDTA", "#7A4FC9"), "FLU": ("Grey · fluoride", "#8E8E93"), "SST": ("Gold · serum", "#D4A017"),
        "URN": ("Urine container", "#E3B505"), "OTH": ("Other", "#C7C7CC")}
TUBE_OF = {"cbc": "EDTA", "hb": "EDTA", "wbc": "EDTA", "plt": "EDTA", "hba1c": "EDTA", "esr": "EDTA", "glu_f": "FLU", "glu_pp": "FLU",
           "ogtt": "FLU", "urine": "URN"}
FASTING = {"glu_f", "lipid", "ogtt"}


def analytes_of(code: str) -> list[str]:
    if code in PANELS:
        return PANELS[code]
    return [code] if code in DEFAULTS else []


def tube_of(code: str) -> str:
    return TUBE_OF.get(code, "SST" if analytes_of(code) else "OTH")


def _lab(db: Session, u: PartnerUser) -> Store:
    s = db.get(Store, u.store_id)
    if not s or s.kind != "lab":
        raise HTTPException(404, "This is for diagnostic labs.")
    return s


def _phone10(p: str) -> str:
    d = "".join(c for c in (p or "") if c.isdigit())
    return d[-10:] if len(d) >= 10 else ""


def _ranges(db: Session, sid: str) -> dict[str, dict]:
    mine = {x.analyte: x for x in db.scalars(select(LabRange).where(LabRange.store_id == sid)).all()}
    out = {}
    for a, (name, unit, lo, hi, lof, hif, cl, ch, dp) in DEFAULTS.items():
        m = mine.get(a)
        out[a] = {"analyte": a, "name": name, "unit": (m.unit if m and m.unit else unit), "dp": dp, "own": bool(m),
                  "lo": m.lo if m else lo, "hi": m.hi if m else hi, "loF": m.lo_f if m else lof, "hiF": m.hi_f if m else hif,
                  "critLo": m.crit_lo if m else cl, "critHi": m.crit_hi if m else ch}
    return out


def ref_text(rg: dict, sex: str = "") -> str:
    lo, hi = (rg["loF"], rg["hiF"]) if sex == "F" and (rg["loF"] is not None or rg["hiF"] is not None) else (rg["lo"], rg["hi"])
    f = lambda x: f"{x:g}"  # noqa: E731
    if lo is not None and hi is not None:
        return f"{f(lo)}–{f(hi)}"
    if hi is not None:
        return f"Below {f(hi + (1 if rg['dp'] == 0 else 0.1))}" if rg["dp"] <= 1 else f"Up to {f(hi)}"
    if lo is not None:
        return f"{f(lo)} or more"
    return ""


def judge(rg: dict, v: float, sex: str = "") -> tuple[str, bool]:
    lo, hi = (rg["loF"], rg["hiF"]) if sex == "F" and (rg["loF"] is not None or rg["hiF"] is not None) else (rg["lo"], rg["hi"])
    crit = (rg["critLo"] is not None and v < rg["critLo"]) or (rg["critHi"] is not None and v > rg["critHi"])
    if lo is not None and v < lo:
        return "low", crit
    if hi is not None and v > hi:
        return "high", crit
    return "ok", crit


# ------------------------------------------------------------------------------------------------ quality control
def westgard(vals: list[float], mean: float, sd: float) -> str:
    """Newest last. Returns the rule the newest run breaks ("" when it passes)."""
    if not vals or sd <= 0:
        return ""
    z = [(v - mean) / sd for v in vals]
    x = z[-1]
    if abs(x) > 3:
        return "1-3s"
    if len(z) >= 2 and ((z[-1] > 2 and z[-2] > 2) or (z[-1] < -2 and z[-2] < -2)):
        return "2-2s"
    if len(z) >= 2 and ((z[-1] > 2 and z[-2] < -2) or (z[-1] < -2 and z[-2] > 2)):
        return "R-4s"
    if len(z) >= 4 and (all(q > 1 for q in z[-4:]) or all(q < -1 for q in z[-4:])):
        return "4-1s"
    if len(z) >= 10 and (all(q > 0 for q in z[-10:]) or all(q < 0 for q in z[-10:])):
        return "10x"
    if abs(x) > 2:
        return "1-2s"
    return ""


def _qc_state(db: Session, sid: str) -> dict[str, dict]:
    """The latest control per analyte, today. reject holds patient results; warn does not."""
    t0 = datetime.combine(date.today(), datetime.min.time()).timestamp()
    out: dict[str, dict] = {}
    for q in db.scalars(select(LabQC).where(LabQC.store_id == sid, LabQC.t >= t0).order_by(LabQC.t)).all():
        out[q.analyte] = {"rule": q.rule, "value": q.value, "t": q.t, "level": q.level,
                          "state": "reject" if q.rule and q.rule != "1-2s" else ("warn" if q.rule == "1-2s" else "pass")}
    return out


class QCIn(BaseModel):
    analyte: str
    level: int = Field(1, ge=1, le=3)
    value: float
    action: str = ""


@r.post("/qc")
def add_qc(body: QCIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    tg = db.get(LabQCTarget, (s.id, body.analyte, body.level))
    if not tg:
        raise HTTPException(400, "Set this control's target and SD first.")
    prev = [q.value for q in db.scalars(select(LabQC).where(LabQC.store_id == s.id, LabQC.analyte == body.analyte, LabQC.level == body.level)
                                        .order_by(LabQC.t.desc(), LabQC.id.desc()).limit(11)).all()][::-1]
    rule = westgard(prev + [body.value], tg.mean, tg.sd)
    q = LabQC(store_id=s.id, analyte=body.analyte, level=body.level, value=body.value, rule=rule, action=body.action[:240], by=u.id)
    db.add(q)
    db.flush()
    from .activity import act
    act(db, u, "lab", f"Control {body.analyte} level {body.level} · {body.value:g}" + (f" · {rule}" if rule else " · pass") + (f" · {body.action[:80]}" if body.action else ""), q.id)
    return {"rule": rule, "state": "reject" if rule and rule != "1-2s" else ("warn" if rule else "pass")}


class TargetIn(BaseModel):
    analyte: str
    level: int = Field(1, ge=1, le=3)
    mean: float
    sd: float = Field(gt=0)
    lot: str = ""


@r.put("/qc/target")
def set_target(body: TargetIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    if body.analyte not in DEFAULTS:
        raise HTTPException(400, "Unknown test")
    t = db.get(LabQCTarget, (s.id, body.analyte, body.level))
    if not t:
        t = LabQCTarget(store_id=s.id, analyte=body.analyte, level=body.level, mean=body.mean, sd=body.sd)
        db.add(t)
    if body.lot and body.lot != t.lot:
        t.lot_from = date.today().isoformat()
    t.mean, t.sd, t.lot = body.mean, body.sd, body.lot[:40] or t.lot
    return {"ok": True}


@r.get("/qc")
def qc(analyte: str = "", level: int = 1, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    targets = db.scalars(select(LabQCTarget).where(LabQCTarget.store_id == s.id)).all()
    if not analyte and targets:
        state = _qc_state(db, s.id)
        bad = [t for t in targets if state.get(t.analyte, {}).get("state") in ("reject", "warn")]
        analyte, level = ((bad or targets)[0].analyte, (bad or targets)[0].level)
    tg = next((t for t in targets if t.analyte == analyte and t.level == level), None)
    runs = db.scalars(select(LabQC).where(LabQC.store_id == s.id, LabQC.analyte == analyte, LabQC.level == level)
                      .order_by(LabQC.t.desc(), LabQC.id.desc()).limit(20)).all()[::-1]
    note = ""
    if tg and tg.lot_from and len(runs) >= 4:
        # Only worth saying when the lot changed inside this run history and the drift began after it.
        cut = datetime.strptime(tg.lot_from, "%Y-%m-%d").timestamp()
        before = [(q.value - tg.mean) / tg.sd for q in runs if q.t < cut]
        after = [(q.value - tg.mean) / tg.sd for q in runs if q.t >= cut]
        if len(before) >= 2 and len(after) >= 2 and abs(sum(after) / len(after) - sum(before) / len(before)) >= 1:
            note = f"The reagent lot changed on {datetime.strptime(tg.lot_from, '%Y-%m-%d').strftime('%-d %b')}, and the runs moved after it."
    return {"analyte": analyte, "level": level, "name": DEFAULTS.get(analyte, (analyte,))[0] if analyte else "",
            "unit": DEFAULTS.get(analyte, ("", ""))[1] if analyte else "",
            "target": {"mean": tg.mean, "sd": tg.sd, "lot": tg.lot, "lotFrom": tg.lot_from} if tg else None,
            "runs": [{"v": q.value, "t": q.t, "rule": q.rule, "action": q.action} for q in runs],
            "controls": [{"analyte": t.analyte, "level": t.level, "name": DEFAULTS.get(t.analyte, (t.analyte,))[0]} for t in targets],
            "state": _qc_state(db, s.id), "note": note}


class DeviceIn(BaseModel):
    name: str
    model: str = ""
    analytes: list[str] = []
    offline: bool | None = None


@r.get("/devices")
def devices(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    state = _qc_state(db, s.id)
    out = []
    for d in db.scalars(select(LabDevice).where(LabDevice.store_id == s.id).order_by(LabDevice.t)).all():
        if d.offline_since:
            st, note = "offline", f"Offline {max(1, (now() - d.offline_since) // 60)} min · enter results by hand"
        elif any(state.get(a, {}).get("state") == "reject" for a in d.analytes):
            st, note = "check", "Control failed · results held"
        elif any(state.get(a, {}).get("state") == "warn" for a in d.analytes):
            st, note = "check", "Control warning · rerun before releasing"
        elif any(a not in state for a in d.analytes if db.get(LabQCTarget, (s.id, a, 1))):
            st, note = "check", "Run today’s control"
        else:
            st, note = "ok", "Controls passed today"
        out.append({"id": d.id, "name": d.name, "model": d.model, "analytes": d.analytes, "status": st, "note": note})
    return {"devices": out}


@r.post("/devices")
def add_device(body: DeviceIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    d = LabDevice(store_id=s.id, name=body.name.strip()[:80] or "Analyser", model=body.model.strip()[:80],
                  analytes=[a for a in body.analytes if a in DEFAULTS][:40])
    db.add(d)
    db.flush()
    return {"id": d.id}


@r.post("/devices/{did}")
def device_state(did: str, body: DeviceIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    d = db.get(LabDevice, did)
    if not d or d.store_id != s.id:
        raise HTTPException(404)
    if body.offline is not None:
        d.offline_since = now() if body.offline else None
    return {"ok": True}


# ------------------------------------------------------------------------------------------------ walk-ins
@r.get("/catalog")
def lab_catalog(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    tests = db.scalars(select(LabTest).where(LabTest.store_id == s.id).order_by(LabTest.name)).all()
    rg = _ranges(db, s.id)
    return {"tests": [{"code": t.code, "name": t.name, "price": t.price, "fasting": t.fasting or t.code in FASTING,
                       "tube": tube_of(t.code), "analytes": analytes_of(t.code)} for t in tests],
            "tubes": {k: {"label": v[0], "color": v[1]} for k, v in TUBE.items()},
            "ranges": list(rg.values())}


class PhoneLookupIn(BaseModel):
    phone: str = Field("", max_length=20)


# POST, not GET (13 Dec 2026): a phone number in a web address ends up in access logs and browser history.
@r.post("/patient")
def patient(body: PhoneLookupIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """What this lab itself has on file for a phone number: the last value of each test done here. Never another
    lab's results. Plus whether the number has the app (no name: the patient is at the desk and says who they are)."""
    s = _lab(db, u)
    p = _phone10(body.phone)
    if not p:
        return {"app": False, "last": {}, "patient": None}
    hit = db.scalar(select(User).where(User.phone_ix == phone_key(p)))
    past = db.scalars(select(LabVisit).where(LabVisit.store_id == s.id, LabVisit.phone_ix == blind(p), LabVisit.status == "signed")
                      .order_by(LabVisit.t.desc()).limit(10)).all()
    last: dict[str, dict] = {}
    for v in past:
        for a, x in (v.results or {}).items():
            if a not in last and x.get("v") is not None:
                last[a] = {"v": x["v"], "t": v.signed_at or v.t, "name": DEFAULTS.get(a, (a,))[0]}
    pt = past[0].patient if past else None
    return {"app": bool(hit and hit.household_id), "last": last, "patient": {k: pt.get(k) for k in ("name", "age", "sex")} if pt else None}


class VisitIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    age: int = Field(0, ge=0, le=120)
    sex: str = ""
    phone: str = ""
    referred: str = ""
    tests: list[str]
    pay: str = "cash"
    discount: int = Field(0, ge=0, le=100000)
    sendToApp: bool = False
    orderId: str = ""


def _refer(db: Session, v: LabVisit) -> dict | None:
    """For a booking made from a doctor's prescription: who to call about a critical value, and that the report goes to them."""
    if not v.order_id:
        return None
    from .carelink import erx_of
    o = db.get(Order, v.order_id)
    row = erx_of(db, o) if o else None
    if not row:
        return None
    d, c = db.get(PartnerUser, row.doctor_id), db.get(Store, row.store_id)
    return {"doctor": (row.rx or {}).get("doctor") or (d.name if d else ""), "phone": (d.phone if d and d.phone else "") or (c.phone if c else ""), "clinic": c.name if c else ""}


def visit_json(db: Session, v: LabVisit, rg: dict | None = None, state: dict | None = None) -> dict:
    sex = (v.patient or {}).get("sex", "")
    rows = []
    if rg is not None:
        for t in v.tests:
            for a in analytes_of(t["code"]):
                g = rg[a]
                x = (v.results or {}).get(a, {})
                rows.append({"analyte": a, "test": t["code"], "name": g["name"], "unit": g["unit"], "ref": ref_text(g, sex),
                             "v": x.get("v"), "flag": x.get("flag", ""), "crit": bool(x.get("crit")),
                             "held": (state or {}).get(a, {}).get("state") == "reject"})
    tubes: dict[str, list] = {}
    for t in v.tests:
        tubes.setdefault(t.get("tube", "OTH"), []).append(t["name"])
    return {"id": v.id, "no": v.no, "orderId": v.order_id, "patient": v.patient, "phone": ("•••••" + v.phone[-5:]) if v.phone else "",
            "referred": v.referred, "refer": _refer(db, v), "tests": v.tests, "total": v.total, "pay": v.pay, "status": v.status, "t": v.t,
            "collectedAt": v.collected_at, "sendApp": bool(v.household_id), "rows": rows, "checks": v.checks or {},
            "critical": [x for x in rows if x["crit"]], "signedAt": v.signed_at,
            "pq": {"alg": v.pq_sig.get("alg"), "kid": v.pq_sig.get("kid")} if v.pq_sig else None,
            "labels": [{"tube": k, "label": TUBE[k][0], "color": TUBE[k][1], "tests": n, "code": f"{v.no}-{i + 1}"}
                       for i, (k, n) in enumerate(tubes.items())]}


@r.post("/visits")
def register(body: VisitIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    if not body.tests:
        raise HTTPException(400, "Choose at least one test.")
    have = {t.code: t for t in db.scalars(select(LabTest).where(LabTest.store_id == s.id, LabTest.code.in_(body.tests))).all()}
    tests = [{"code": c, "name": have[c].name, "price": have[c].price, "tube": tube_of(c)} for c in body.tests if c in have]
    if not tests:
        raise HTTPException(400, "These tests are not on your price list.")
    day = date.today().strftime("%y%m%d")
    n = (db.scalar(select(func.count()).select_from(LabVisit).where(LabVisit.store_id == s.id, LabVisit.no.like(f"{day}%"))) or 0) + 1
    p = _phone10(body.phone)
    v = LabVisit(store_id=s.id, no=f"{day}{n:03d}", order_id=body.orderId[:32], phone=p, referred=body.referred.strip()[:120],
                 patient={"name": body.name.strip(), "age": body.age, "sex": body.sex if body.sex in ("M", "F", "O") else ""},
                 tests=tests, total=max(0, sum(t["price"] for t in tests) - body.discount), pay=body.pay if body.pay in ("cash", "upi", "card", "app") else "cash",
                 by=u.id)
    if body.sendToApp and p:
        hit = db.scalar(select(User).where(User.phone_ix == phone_key(p)))
        if hit and hit.household_id:
            v.household_id = hit.household_id
    db.add(v)
    db.flush()
    return {"visit": visit_json(db, v)}


@r.get("/visits")
def visits(status: str = "open", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    q = select(LabVisit).where(LabVisit.store_id == s.id)
    if status == "open":
        q = q.where(LabVisit.status != "signed")
    else:
        q = q.where(LabVisit.t >= time.time() - 7 * 86400)
    rows = db.scalars(q.order_by(LabVisit.t.desc()).limit(200)).all()
    rg, st = _ranges(db, s.id), _qc_state(db, s.id)
    t0 = datetime.combine(date.today(), datetime.min.time()).timestamp()
    today = db.scalars(select(LabVisit).where(LabVisit.store_id == s.id, LabVisit.t >= t0)).all()
    lastp: dict[str, dict] = {}
    out = []
    for v in rows:
        j = visit_json(db, v, rg, st)
        if v.phone and v.status != "signed":
            if v.phone not in lastp:
                prev = db.scalars(select(LabVisit).where(LabVisit.store_id == s.id, LabVisit.phone_ix == blind(v.phone), LabVisit.status == "signed")
                                  .order_by(LabVisit.t.desc()).limit(10)).all()
                m: dict[str, dict] = {}
                for pv in prev:
                    for a, x in (pv.results or {}).items():
                        if a not in m and x.get("v") is not None:
                            m[a] = {"v": x["v"], "t": pv.signed_at or pv.t}
                lastp[v.phone] = m
            for row in j["rows"]:
                row["last"] = lastp[v.phone].get(row["analyte"])
        out.append(j)
    return {"visits": out,
            "counts": {"today": len(today), "collected": sum(1 for v in today if v.status != "registered"),
                       "waiting": sum(1 for v in today if v.status == "registered")}}


def _visit(db: Session, s: Store, vid: str) -> LabVisit:
    v = db.get(LabVisit, vid)
    if not v or v.store_id != s.id:
        raise HTTPException(404)
    return v


@r.post("/visits/{vid}/collected")
def collected(vid: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    v = _visit(db, s, vid)
    if v.status == "registered":
        v.status, v.collected_at = "collected", now()
    return {"visit": visit_json(db, v)}


class ResultsIn(BaseModel):
    values: dict[str, float | None]


@r.put("/visits/{vid}/results")
def put_results(vid: str, body: ResultsIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    v = _visit(db, s, vid)
    if v.status == "signed":
        raise HTTPException(409, "This report is signed. Rerun a test to change it.")
    rg = _ranges(db, s.id)
    want = {a for t in v.tests for a in analytes_of(t["code"])}
    res = dict(v.results or {})
    sex = (v.patient or {}).get("sex", "")
    for a, val in body.values.items():
        if a not in want:
            continue
        if val is None:
            res.pop(a, None)
            continue
        flag, crit = judge(rg[a], float(val), sex)
        res[a] = {"v": float(val), "flag": flag, "crit": crit}
    v.results = res
    if v.status in ("registered", "collected") and res:
        v.status = "resulted" if all(a in res for a in want) else v.status if v.status == "collected" else "collected"
        if v.collected_at is None:
            v.collected_at = now()
    return {"visit": visit_json(db, v, rg, _qc_state(db, s.id))}


class CheckIn(BaseModel):
    hold: bool | None = None         # held for a rerun: nothing is signed or sent until it is released
    sample: bool | None = None
    rerun: dict[str, float] | None = None
    called: str | None = None        # who was told and what they said


@r.post("/visits/{vid}/checks")
def checks(vid: str, body: CheckIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    v = _visit(db, s, vid)
    c = dict(v.checks or {})
    if body.hold is not None:
        c["hold"] = {"t": now(), "by": u.name or u.email} if body.hold else None
        from .activity import act
        act(db, u, "lab", f"{'Held' if body.hold else 'Released'} {v.no} · {(v.patient or {}).get('name', '')}" + (" for a rerun" if body.hold else ""), v.id)
    if body.sample is not None:
        c["sample"] = now() if body.sample else None
    if body.rerun:
        c["rerun"] = {**(c.get("rerun") or {}), **{k: float(x) for k, x in body.rerun.items()}}
    if body.called is not None:
        c["called"] = {"t": now(), "by": u.name or u.email, "note": body.called.strip()[:240]} if body.called.strip() else None
    v.checks = c
    return {"visit": visit_json(db, v, _ranges(db, s.id), _qc_state(db, s.id))}


def report_canon(s: Store, v: LabVisit, rows: list[dict], signer: str) -> bytes:
    """The content a report signature covers: who, which tests, every value and flag, who signed and when. The PDF is
    drawn from exactly this, so checking the signature checks what the family reads."""
    body = {"lab": s.id, "no": v.no, "visit": v.id, "patient": {k: (v.patient or {}).get(k, "") for k in ("name", "age", "sex")},
            "rows": [{"a": x.get("analyte"), "v": x.get("v"), "unit": x.get("unit"), "flag": x.get("flag", "")} for x in rows],
            "signer": signer, "signedAt": v.signed_at}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _pdf(s: Store, v: LabVisit, rows: list[dict], signer: str) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    y = h - 20 * mm
    c.setFont("Helvetica-Bold", 15)
    c.drawString(18 * mm, y, s.name)
    c.setFont("Helvetica", 9)
    c.drawRightString(w - 18 * mm, y, (f"NABL {s.licence} · " if s.licence else "") + (s.area or s.city or ""))
    y -= 6 * mm
    c.setStrokeColorRGB(0.04, 0.54, 0.49)
    c.setLineWidth(1.5)
    c.line(18 * mm, y, w - 18 * mm, y)
    y -= 8 * mm
    pt = v.patient or {}
    c.setFont("Helvetica", 10)
    c.drawString(18 * mm, y, f"{pt.get('name', '')} · {pt.get('age') or ''} {pt.get('sex') or ''} · Sample {v.no}")
    c.drawRightString(w - 18 * mm, y, f"Referred by {v.referred or 'self'}")
    y -= 5 * mm
    c.drawString(18 * mm, y, f"Collected {datetime.fromtimestamp(v.collected_at or v.t).strftime('%d %b %Y, %I:%M %p')}")
    y -= 10 * mm
    c.setFont("Helvetica-Bold", 9)
    for x, t in ((18, "TEST"), (90, "RESULT"), (120, "UNIT"), (145, "REFERENCE")):
        c.drawString(x * mm, y, t)
    y -= 6 * mm
    crit = [r_ for r_ in rows if r_["crit"]]
    if crit:
        c.setFillColorRGB(0.7, 0.15, 0.12)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(18 * mm, y, "CRITICAL: " + ", ".join(f"{x['name']} {x['v']:g} {x['unit']}" for x in crit) + " · doctor informed")
        c.setFillColorRGB(0, 0, 0)
        y -= 8 * mm
    for x in rows:
        if x["v"] is None:
            continue
        c.setFont("Helvetica-Bold" if x["flag"] != "ok" else "Helvetica", 10)
        c.drawString(18 * mm, y, x["name"])
        c.drawString(90 * mm, y, f"{x['v']:g}" + (" H" if x["flag"] == "high" else " L" if x["flag"] == "low" else ""))
        c.setFont("Helvetica", 10)
        c.drawString(120 * mm, y, x["unit"])
        c.drawString(145 * mm, y, x["ref"])
        y -= 6.5 * mm
        if y < 40 * mm:
            c.showPage()
            y = h - 25 * mm
    y -= 12 * mm
    c.setFont("Helvetica", 9)
    c.drawRightString(w - 18 * mm, y, "Checked and signed by")
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(w - 18 * mm, y - 5 * mm, signer)
    c.setFont("Helvetica", 7.5)
    c.drawString(18 * mm, 15 * mm, "Results are judged against this laboratory's reference ranges. Please discuss them with your doctor.")
    if v.pq_sig:
        c.drawString(18 * mm, 11 * mm, f"Digitally signed with Ed25519 + ML-DSA-65 (post-quantum) · key {v.pq_sig.get('kid', '')} · verify at urbanhealth.in/api/v1/pqc")
    c.save()
    return buf.getvalue()


@r.post("/visits/{vid}/sign")
def sign(vid: str, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    if u.role not in SIGNERS:
        raise HTTPException(403, "The pathologist or the owner signs reports.")
    v = _visit(db, s, vid)
    if v.status == "signed":
        return {"visit": visit_json(db, v, _ranges(db, s.id), _qc_state(db, s.id))}
    rg, st = _ranges(db, s.id), _qc_state(db, s.id)
    j = visit_json(db, v, rg, st)
    if any(x["v"] is None for x in j["rows"]):
        raise HTTPException(400, "Enter every result first.")
    if any(x["held"] for x in j["rows"]):
        raise HTTPException(409, "A control failed for one of these tests. Rerun the control before releasing.")
    if (v.checks or {}).get("hold"):
        raise HTTPException(409, "This report is held for a rerun. Release it once the rerun is in.")
    if j["critical"]:
        c = v.checks or {}
        if not c.get("sample"):
            raise HTTPException(409, "Check the sample for damage before signing a critical value.")
        if not c.get("called"):
            raise HTTPException(409, "Tell the doctor about the critical value first, and note who you spoke to.")
    signer = (u.name or "Pathologist") + (f", Reg. {u.reg_no}" if u.reg_no else "")
    v.status, v.signed_by, v.signed_at = "signed", u.id, now()
    from . import pqc
    v.pq_sig = pqc.sign(report_canon(s, v, j["rows"], signer), "lab-report")
    data = _pdf(s, v, j["rows"], signer)
    sent = _deliver(db, s, v, data, u, j)
    from .carelink import critical_to_doctor
    critical_to_doctor(db, s, v, j["critical"], u)
    from .activity import act
    act(db, u, "lab", f"Signed report {v.no} · {(v.patient or {}).get('name', '')}" + (f" · {len(j['critical'])} critical" if j["critical"] else ""), v.id)
    # a link the lab can send with its PDF, so a patient without the app can still open the report
    from .replink import link_json, make
    lk = make(db, s, v, j["rows"], signer)
    db.commit()
    return {"visit": visit_json(db, v, rg, st), "sent": sent, "link": link_json(lk, request)}


def _deliver(db: Session, s: Store, v: LabVisit, data: bytes, u: PartnerUser, j: dict) -> bool:
    """A booking's report goes to the family exactly as an uploaded report would. A walk-in's goes only if they
    asked for it at the desk."""
    from . import storage
    from .inbox import notify
    from .partner import _to_person_records
    name = f"{s.name} report {time.strftime('%d-%m-%Y')}.pdf"
    tests = ", ".join(t["name"] for t in v.tests[:3])
    crit = j["critical"]
    if v.order_id:
        o = db.get(Order, v.order_id)
        if o and o.store_id == s.id:
            storage.put(db, o.household_id, f"labrep_{o.id}", data, "application/pdf", name, "partner:" + u.id)
            _to_person_records(db, o, s, data, "application/pdf", name, u)
            o.timeline = (o.timeline or []) + [{"s": "report_uploaded", "t": now(), "by": u.email}, {"s": "ready", "t": now(), "by": u.email}]
            o.status = "ready"
            notify(db, o.household_id, "lab_result", f"Your report is ready · {s.name}",
                   ("One result needs your doctor’s attention; they have been told. " if crit else "") + f"{tests}.",
                   {"order": o.id, "fileId": f"labrep_{o.id}", "store": s.name, "name": name, "mime": "application/pdf", "size": len(data),
                    "tests": [t["name"] for t in v.tests], "critical": bool(crit)}, o.member_id or "", "/app/summary#body")
            return True
    if v.household_id:
        from .models import Person
        fid = f"labwalk_{v.id}"
        storage.put(db, v.household_id, fid, data, "application/pdf", name, "partner:" + u.id)
        hit = db.scalar(select(User).where(User.household_id == v.household_id, User.phone_ix == phone_key(v.phone)))
        member = (hit.member_id if hit and getattr(hit, "member_id", None) else "") or ""
        if member and db.get(Person, member):
            fake = types.SimpleNamespace(id=v.id, household_id=v.household_id, member_id=member, items=[{"name": t["name"]} for t in v.tests])
            _to_person_records(db, fake, s, data, "application/pdf", name, u)
        notify(db, v.household_id, "lab_result", f"Your report is ready · {s.name}",
               ("One result needs your doctor’s attention; please keep your phone close. " if crit else "") + f"{tests}.",
               {"fileId": fid, "store": s.name, "name": name, "mime": "application/pdf", "size": len(data), "critical": bool(crit)},
               member, "/app/summary#body")
        return True
    return False


@r.get("/visits/{vid}/report.pdf")
def report_pdf(vid: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    v = _visit(db, s, vid)
    if v.status != "signed":
        raise HTTPException(409, "Not signed yet")
    signer = db.get(PartnerUser, v.signed_by)
    j = visit_json(db, v, _ranges(db, s.id), {})
    data = _pdf(s, v, j["rows"], (signer.name if signer else "Pathologist") + (f", Reg. {signer.reg_no}" if signer and signer.reg_no else ""))
    return Response(data, media_type="application/pdf", headers={"content-disposition": f'inline; filename="{v.no}.pdf"', "Cache-Control": "private, no-store"})


class RangeIn(BaseModel):
    analyte: str
    lo: float | None = None
    hi: float | None = None
    loF: float | None = None
    hiF: float | None = None
    critLo: float | None = None
    critHi: float | None = None
    unit: str = ""


@r.put("/ranges")
def set_range(body: RangeIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = _lab(db, u)
    if u.role not in SIGNERS:
        raise HTTPException(403, "The pathologist or the owner sets ranges.")
    if body.analyte not in DEFAULTS:
        raise HTTPException(400, "Unknown test")
    _check_range(body)
    x = db.get(LabRange, (s.id, body.analyte)) or LabRange(store_id=s.id, analyte=body.analyte)
    x.lo, x.hi, x.lo_f, x.hi_f, x.crit_lo, x.crit_hi = body.lo, body.hi, body.loF, body.hiF, body.critLo, body.critHi
    x.unit, x.t = body.unit[:20] or DEFAULTS[body.analyte][1], now()
    db.merge(x)
    from .activity import act
    act(db, u, "range", f"Set the reference range for {DEFAULTS[body.analyte][0]}", body.analyte)
    db.flush()
    return {"ok": True, "range": _ranges(db, s.id)[body.analyte]}


def _check_range(b: RangeIn) -> None:
    """A range a report can be printed from: each pair in order, and the critical limits outside the normal range."""
    for lo, hi, what in ((b.lo, b.hi, "normal range"), (b.loF, b.hiF, "range for women"), (b.critLo, b.critHi, "critical limits")):
        for v in (lo, hi):
            if v is not None and (v < 0 or v != v or v > 1e7):
                raise HTTPException(400, f"Check the {what}: values are positive numbers.")
        if lo is not None and hi is not None and lo >= hi:
            raise HTTPException(400, f"Check the {what}: the low value must be below the high value.")
    if b.lo is None and b.hi is None:
        raise HTTPException(400, "Enter at least a low or a high value for the normal range.")
    lows = [v for v in (b.lo, b.loF) if v is not None]
    highs = [v for v in (b.hi, b.hiF) if v is not None]
    if b.critLo is not None and lows and b.critLo >= min(lows):
        raise HTTPException(400, "The critical low must be below the normal range.")
    if b.critHi is not None and highs and b.critHi <= max(highs):
        raise HTTPException(400, "The critical high must be above the normal range.")


@r.delete("/ranges/{analyte}")
def reset_range(analyte: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Back to the starting values (the lab no longer prints its own range for this test)."""
    s = _lab(db, u)
    if u.role not in SIGNERS:
        raise HTTPException(403, "The pathologist or the owner sets ranges.")
    if analyte not in DEFAULTS:
        raise HTTPException(404, "Unknown test")
    x = db.get(LabRange, (s.id, analyte))
    if x:
        db.delete(x)
        from .activity import act
        act(db, u, "range", f"Reset the reference range for {DEFAULTS[analyte][0]} to the starting values", analyte)
        db.flush()
    return {"ok": True, "range": _ranges(db, s.id)[analyte]}
