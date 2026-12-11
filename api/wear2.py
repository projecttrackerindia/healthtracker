"""Watches and health devices for the signed-in app (/api/v2/wear), Urban Health, 11 Dec 2026.

The classic app had a Devices tab: Health Connect / Apple Health through the phone app's HealthSync plugin, and
Withings / Oura accounts through api/wearables.py. Both worked on the classic app's anonymous household key, so
none of it reached the signed-in app. This module is the same two roads for a person on /api/v2:

  * POST /import         the phone app read Health Connect or Apple Health (HealthSync.read) and sends the readings.
  * /{p}/start, /{p}/sync, DELETE /{p}   link a Withings or Oura account to one person, pull, unlink.
    The OAuth callback stays api/wearables.callback (the URL each provider has registered); the state carries the
    person's household and id, so the link lands on the right person.

Readings become ordinary `vital` records (the same kind as a reading typed by hand), kept small on purpose: heart
rate is one reading a day (resting when the device says so, otherwise the day's median once the day is over), SpO2
the day's average once the day is over, blood pressure every measurement. Each carries `ext`, the device's own id, so syncing twice adds nothing twice. Steps,
sleep, weight and ECG are counted but not stored yet: the signed-in app has no place to show them.

Fitbit is not offered: Google switched the Fitbit Web API off on 30 October 2026 (docs/wearables.md). Fitbit owners
are covered by Health Connect, where the Fitbit app writes its readings.
"""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import csrf, limit, need_user
from .db import get_db
from .family import decrypt, encrypt
from .models import DeviceLink, HealthRecord, User, now
from .security import sign

r = APIRouter(prefix="/api/v2/wear", dependencies=[Depends(csrf)])

IST = timezone(timedelta(hours=5, minutes=30))
SOURCES = {"hc": "Health Connect", "ah": "Apple Health", "withings": "Withings", "oura": "Oura"}
MAX_DAYS = 30
MAX_NEW = 400


def _person(db: Session, u: User, pid: str, write: bool):
    from .people import person_or_404
    p, a = person_or_404(db, u, pid, "summary")
    if write and not a.writer:
        raise HTTPException(403, "Only they, or their guardian, can connect a device for them.")
    return p, a


def _day(t_ms: int) -> str:
    return datetime.fromtimestamp(t_ms / 1000, IST).strftime("%Y-%m-%d")


def _iso(t_ms: int) -> str:
    return datetime.fromtimestamp(t_ms / 1000, IST).isoformat(timespec="minutes")


def to_vitals(data: dict, src: str, since_ms: int) -> list[tuple[str, dict]]:
    """The HealthSync contract ({heartRate, bloodPressure, spo2, ...}) → (day, vital) pairs, newest kept small."""
    label, out = SOURCES.get(src, src), []
    today = datetime.now(IST).strftime("%Y-%m-%d")      # a day's median or average is saved once the day is over
    hr_by_day: dict[str, list] = {}
    for x in data.get("heartRate") or []:
        try:
            t, bpm = int(x.get("t") or 0), float(x.get("bpm") or 0)
        except (TypeError, ValueError):
            continue
        if t < since_ms or not 25 <= bpm <= 250:
            continue
        hr_by_day.setdefault(_day(t), []).append((t, bpm, bool(x.get("resting"))))
    for d, xs in hr_by_day.items():
        rest = [x for x in xs if x[2]]
        if rest:
            t, bpm, _ = rest[-1]
            out.append((d, {"hr": round(bpm), "rest": True, "src": label, "at": _iso(t), "ext": f"{src}:hr:{d}"}))
        elif d != today:
            out.append((d, {"hr": round(statistics.median(b for _, b, _ in xs)), "src": label, "at": _iso(max(t for t, _, _ in xs)),
                            "ext": f"{src}:hr:{d}", "n": len(xs)}))
    for x in data.get("bloodPressure") or []:
        try:
            t, sys_, dia = int(x.get("t") or 0), round(float(x.get("sys") or 0)), round(float(x.get("dia") or 0))
        except (TypeError, ValueError):
            continue
        if t < since_ms or not (60 <= sys_ <= 260 and 30 <= dia <= 160 and dia < sys_):
            continue
        out.append((_day(t), {"bp": f"{sys_}/{dia}", "src": label, "at": _iso(t), "ext": f"{src}:bp:{x.get('id') or t}"}))
    sp_by_day: dict[str, list] = {}
    for x in data.get("spo2") or []:
        try:
            t, pct = int(x.get("t") or 0), float(x.get("pct") or 0)
        except (TypeError, ValueError):
            continue
        if t >= since_ms and 70 <= pct <= 100:
            sp_by_day.setdefault(_day(t), []).append((t, pct))
    for d, xs in sp_by_day.items():
        if d == today:
            continue
        out.append((d, {"spo2": round(sum(p for _, p in xs) / len(xs)), "src": label, "at": _iso(max(t for t, _ in xs)), "ext": f"{src}:spo2:{d}"}))
    return sorted(out, key=lambda z: z[1]["at"], reverse=True)


def save_vitals(db: Session, u: User, p, data: dict, src: str, days: int) -> dict:
    """Write what is new; report what came and what is not kept yet, so the screen can say so plainly."""
    days = max(1, min(MAX_DAYS, int(days or 7)))
    since_ms = int((datetime.now(IST) - timedelta(days=days)).timestamp() * 1000)
    since_day = _day(since_ms)
    have = set()
    for x in db.scalars(select(HealthRecord).where(HealthRecord.person_id == p.id, HealthRecord.kind == "vital", HealthRecord.day >= since_day)):
        ext = (decrypt(x.blob) or {}).get("ext")
        if ext:
            have.add(ext)
    from .people import index_record
    added = 0
    for day, v in to_vitals(data, src, since_ms):
        if v["ext"] in have or added >= MAX_NEW:
            continue
        rec = HealthRecord(person_id=p.id, kind="vital", blob=encrypt(v), day=day, by_user=u.id)
        db.add(rec)
        db.flush()
        index_record(db, rec, v)
        have.add(v["ext"])
        added += 1
    counts = {k: len(data.get(k) or []) for k in ("heartRate", "bloodPressure", "spo2", "steps", "sleep", "weight", "ecg")}
    return {"added": added, "read": counts, "notKept": [k for k in ("steps", "sleep", "weight", "ecg") if counts[k]]}


# ------------------------------------------------------------------------------------------------ the phone
class ImportIn(BaseModel):
    person: str = Field(..., max_length=32)
    src: str = Field("hc", pattern="^(hc|ah)$")
    days: int = 30
    data: dict = {}


@r.post("/import")
def import_phone(body: ImportIn, request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    limit(request, f"wearimp:{u.id}", 30, 3600)
    p, _ = _person(db, u, body.person, write=True)
    res = save_vitals(db, u, p, body.data or {}, body.src, body.days)
    db.commit()
    return res


# ------------------------------------------------------------------------------------------------ watch accounts
@r.get("/status")
def status(person: str, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    from .wearables import PROVIDERS, enabled
    p, a = _person(db, u, person, write=False)
    links = {l.provider: l for l in db.scalars(select(DeviceLink).where(DeviceLink.household_id == p.household_id, DeviceLink.member_id == p.id,
                                                                     DeviceLink.provider.in_(list(PROVIDERS)))).all()}
    return {"canChange": a.writer,
            "providers": [{"id": k, "label": c["label"], "about": c["about"], "enabled": enabled(k),
                           "linked": k in links, "lastSync": links[k].last_sync if k in links else None} for k, c in PROVIDERS.items()],
            "closed": [{"id": "fitbit", "label": "Fitbit", "about": "Google switched off Fitbit account linking on 30 October 2026. "
                        "On Android, the Fitbit app shares with Health Connect: sync from the phone instead."}]}


class PersonIn(BaseModel):
    person: str = Field(..., max_length=32)
    days: int = 7


@r.post("/{prov}/start")
def start(prov: str, body: PersonIn, request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    from urllib.parse import urlencode
    from .wearables import _cfg, _id, _redirect, enabled
    c = _cfg(prov)
    if not enabled(prov):
        raise HTTPException(503, f"{c['label']} linking is not switched on yet.")
    p, _ = _person(db, u, body.person, write=True)
    limit(request, f"wear:{prov}:{u.id}", 10, 3600)
    # the classic callback reads h (household) and m (member); for a person those are their household and id
    state = sign({"k": "wear", "p": prov, "h": p.household_id, "m": p.id, "u": u.id, "v": 2, "t": now()})
    q = {"response_type": "code", "client_id": _id(prov), "scope": c["scope"], "state": state, "redirect_uri": _redirect(request, prov)}
    return {"url": f"{c['auth']}?{urlencode(q)}"}


def _link(db: Session, p, prov: str) -> DeviceLink | None:
    return db.scalar(select(DeviceLink).where(DeviceLink.household_id == p.household_id, DeviceLink.member_id == p.id, DeviceLink.provider == prov))


@r.post("/{prov}/sync")
def sync(prov: str, body: PersonIn, request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    from .wearables import _cfg, _oura, _token, _withings
    c = _cfg(prov)
    p, _ = _person(db, u, body.person, write=True)
    l = _link(db, p, prov)
    if not l:
        raise HTTPException(404, f"{c['label']} is not linked for {p.name or 'this person'}.")
    limit(request, f"wearsync:{prov}:{u.id}", 30, 3600)
    days = max(1, min(MAX_DAYS, body.days))
    at = _token(db, l)
    data = _withings(at, days) if prov == "withings" else _oura(at, days)
    res = save_vitals(db, u, p, data, prov, days)
    l.last_sync = now()
    db.commit()
    return {**res, "lastSync": l.last_sync}


@r.delete("/{prov}")
def unlink(prov: str, person: str, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    from .wearables import _cfg
    _cfg(prov)
    p, _ = _person(db, u, person, write=True)
    l = _link(db, p, prov)
    if not l:
        raise HTTPException(404, "Not linked")
    db.delete(l)
    db.commit()
    return {"ok": True, "note": "Readings already saved stay in the record."}
