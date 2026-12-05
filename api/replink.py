"""Report links: a lab's signed report, opened by the patient without the app.

When a lab signs a walk-in's report, a link is made for the phone number given at the desk. The lab sends it with
its PDF (WhatsApp or SMS, in the lab's own name). The page shows the lab's own values, ranges and marks on the body,
nothing more: no diagnosis is added. The patient can download the PDF, or save the report to a free family account.

Security: an unguessable code (only its hash is used for lookup), the last four digits of the patient's phone to open
it, a lock after five wrong tries, rate limits per address and per link, a 7-day life, and a copy of the report made
at signing so the page cannot change afterwards. Saving needs a signed-in account and the key the open step returned.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import os
import re
import secrets
import time

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import csrf, limit, need_user
from .db import get_db
from .family import decrypt, encrypt
from .models import LabVisit, PartnerUser, ReportLink, Store, User, new_id, now
from .partner import me as partner_me

DAYS = 7
r = APIRouter(prefix="/api/v2", dependencies=[Depends(csrf)])
lab = APIRouter(prefix="/api/partner/lab")   # the partner cookie is same-site only, as for the rest of the desk
pub = APIRouter()


def _h(code: str) -> str:
    return hashlib.sha256(("rl:" + code).encode()).hexdigest()


def _key(x: ReportLink) -> str:
    """Proof that the caller opened the link with the right digits; needed to download the PDF or save the report."""
    return hmac.new(os.getenv("SECRET_KEY", "dev").encode(), f"rl|{x.id}|{x.last4}|{x.created}".encode(), hashlib.sha256).hexdigest()[:40]


def _code(x: ReportLink) -> str:
    try:
        return (decrypt(x.code_enc) or {}).get("c", "")
    except Exception:
        return ""


def _base(request: Request) -> str:
    b = str(request.base_url).rstrip("/")
    return b if request.base_url.hostname in ("localhost", "127.0.0.1", "testserver") else b.replace("http://", "https://")


def _num(v) -> str:
    try:
        f = float(v)
        return str(int(f)) if f == int(f) else f"{f:.2f}".rstrip("0").rstrip(".")
    except Exception:
        return str(v)


def _snap(s: Store, v: LabVisit, rows: list[dict], signer: str) -> dict:
    p = v.patient or {}
    return {"lab": s.name, "area": s.area or s.city or "", "no": v.no, "date": time.strftime("%Y-%m-%d", time.localtime(v.signed_at or now())),
            "patient": {"name": p.get("name", ""), "age": p.get("age", ""), "sex": p.get("sex", "")}, "signer": signer,
            "rows": [{"code": x["analyte"], "test": x["name"], "value": _num(x["v"]), "unit": x.get("unit", ""), "ref": x.get("ref", ""),
                      "flag": {"ok": "normal"}.get(x.get("flag") or "ok", x.get("flag"))} for x in rows if x.get("v") is not None]}


def make(db: Session, s: Store, v: LabVisit, rows: list[dict], signer: str) -> ReportLink | None:
    """Called when a report is signed. One live link per visit; a visit with no phone number gets none (the desk prints the QR instead)."""
    old = db.scalar(select(ReportLink).where(ReportLink.visit_id == v.id, ReportLink.revoked == 0))
    if old:
        return old
    code = secrets.token_urlsafe(9)
    x = ReportLink(code_hash=_h(code), code_enc=encrypt({"c": code}), store_id=s.id, visit_id=v.id, last4=(v.phone or "")[-4:],
                   blob=encrypt(_snap(s, v, rows, signer)), expires=now() + DAYS * 86400)
    db.add(x)
    db.flush()
    return x


def link_json(x: ReportLink | None, request: Request) -> dict | None:
    if not x:
        return None
    c = _code(x)
    return {"id": x.id, "url": f"{_base(request)}/r/{c}" if c else "", "phone": bool(x.last4), "opens": x.opens, "openedAt": x.opened_at,
            "savedAt": x.saved_at, "expires": x.expires, "live": not x.revoked and x.expires > now() and x.tries < 5, "locked": x.tries >= 5}


def for_visits(db: Session, ids: list[str]) -> dict[str, ReportLink]:
    if not ids:
        return {}
    return {x.visit_id: x for x in db.scalars(select(ReportLink).where(ReportLink.visit_id.in_(ids), ReportLink.revoked == 0)).all()}


def _live(db: Session, code: str) -> ReportLink:
    x = db.scalar(select(ReportLink).where(ReportLink.code_hash == _h(code))) if re.fullmatch(r"[A-Za-z0-9_-]{8,24}", code or "") else None
    if not x or x.revoked or x.expires <= now():
        raise HTTPException(404, "This link has ended. Please ask the lab to send it again.")
    if x.tries >= 5:
        raise HTTPException(423, "This link is locked after too many wrong tries. Please ask the lab to send a new one.")
    return x


# ------------------------------------------------------------------------------------------------ the patient's page
@pub.get("/r/{code}", include_in_schema=False)
def page(code: str, request: Request):
    limit(request, "rl-view", 120, 3600)
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "site", "report.html")
    return FileResponse(path, media_type="text/html", headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer"})


class OpenIn(BaseModel):
    last4: str = Field("", max_length=8)


@pub.post("/api/pub/r/{code}/open", dependencies=[Depends(csrf)], include_in_schema=False)
def open_link(code: str, body: OpenIn, request: Request, db: Session = Depends(get_db, scope="function")):
    limit(request, "rl-open", 30, 3600)
    limit(request, "rl-open", 12, 3600, subject=code)
    x = _live(db, code)
    d = re.sub(r"\D", "", body.last4)[-4:]
    if x.last4 and not secrets.compare_digest(d, x.last4):
        x.tries += 1
        db.commit()
        left = max(0, 5 - x.tries)
        raise HTTPException(403, f"Those digits do not match. {left} {'try' if left == 1 else 'tries'} left." if left else "This link is now locked. Please ask the lab to send a new one.")
    snap = decrypt(x.blob)
    x.opens += 1
    x.opened_at = x.opened_at or now()
    db.commit()
    first = (snap["patient"].get("name") or "").strip()
    return {"lab": snap["lab"], "area": snap.get("area", ""), "date": snap["date"], "patient": {"name": first, "sex": snap["patient"].get("sex", "")},
            "rows": snap.get("rows", []), "pdf": True, "key": _key(x), "saved": bool(x.saved_at), "needDigits": bool(x.last4)}


@pub.get("/api/pub/r/{code}/meta", include_in_schema=False)
def meta(code: str, request: Request, db: Session = Depends(get_db, scope="function")):
    """What the page may show before the digits: the lab's name only, and whether digits are asked for."""
    limit(request, "rl-view", 120, 3600)
    x = _live(db, code)
    return {"lab": decrypt(x.blob).get("lab", ""), "needDigits": bool(x.last4)}


class KeyIn(BaseModel):
    key: str = Field("", max_length=64)


def _checked(db: Session, code: str, key: str) -> ReportLink:
    x = _live(db, code)
    if not secrets.compare_digest(key or "", _key(x)):
        raise HTTPException(403, "Please open the link again.")
    return x


def _pdf_of(db: Session, x: ReportLink) -> tuple[bytes, str]:
    snap = decrypt(x.blob)
    if x.file_id:
        from . import storage
        got = storage.get(db, x.store_id, x.file_id)
        if not got:
            raise HTTPException(404, "The report file is not available. Please ask the lab.")
        return got[1], f"{snap['lab']} report.pdf"
    from .labdesk import _pdf, _ranges, visit_json
    s, v = db.get(Store, x.store_id), db.get(LabVisit, x.visit_id)
    if not s or not v:
        raise HTTPException(404, "The report file is not available. Please ask the lab.")
    j = visit_json(db, v, _ranges(db, s.id), {})
    return _pdf(s, v, j["rows"], snap.get("signer") or "Pathologist"), f"{s.name} report {v.no}.pdf"


@pub.post("/api/pub/r/{code}/pdf", dependencies=[Depends(csrf)], include_in_schema=False)
def pdf(code: str, body: KeyIn, request: Request, db: Session = Depends(get_db, scope="function")):
    limit(request, "rl-pdf", 30, 3600)
    data, name = _pdf_of(db, _checked(db, code, body.key))
    return Response(data, media_type="application/pdf", headers={"content-disposition": f'attachment; filename="{re.sub(r"[^A-Za-z0-9 ._-]", "", name)}"', "Cache-Control": "private, no-store"})


# ------------------------------------------------------------------------------------------------ save to my family
class ClaimIn(BaseModel):
    key: str = Field("", max_length=64)
    person: str = Field("", max_length=40)
    mark: bool = False   # an uploaded PDF goes through the app's own "add a report" reading; this only records that it was saved


@r.post("/report-links/{code}/claim")
def claim(code: str, body: ClaimIn, request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    """File the lab's report under one person in the signed-in family. The person is chosen by the family, never guessed:
    a son may be saving his mother's report."""
    import datetime as _dt

    from . import storage
    from .models import HealthRecord
    from .people import index_record, person_or_404
    limit(request, "rl-claim", 20, 3600)
    x = _checked(db, code, body.key)
    p, a = person_or_404(db, u, body.person)
    if not a.writer:
        raise HTTPException(403, "You can only add reports for people you manage.")
    snap = decrypt(x.blob)
    if body.mark and x.file_id:
        if not x.saved_at:
            x.saved_at, x.saved_household = now(), p.household_id
            db.commit()
        return {"ok": True, "person": p.id, "record": ""}
    sha = hashlib.sha256((x.id + "|" + p.id).encode()).hexdigest()
    for old in db.scalars(select(HealthRecord).where(HealthRecord.person_id == p.id, HealthRecord.kind == "report")).all():
        try:
            if (decrypt(old.blob) or {}).get("sha") == sha:
                return {"ok": True, "person": p.id, "record": old.id, "already": True}
        except Exception:
            continue
    data, name = _pdf_of(db, x)
    fid = new_id("f")
    storage.put(db, p.id, fid, data, "application/pdf", name, "lablink:" + x.id)
    rows = snap.get("rows", [])
    tests = [t["test"] for t in rows]
    rec = {"title": (", ".join(tests[:2]) + (f" +{len(tests) - 2}" if len(tests) > 2 else "")) or "Lab report", "doc": "report", "lab": snap["lab"],
           "date": snap.get("date") or _dt.date.today().isoformat(), "findings": rows, "medicines": [], "summary": "", "focus": [], "followups": [],
           "questions": [], "warnings": [], "engine": "lab", "mime": "application/pdf", "name": name[:120], "checked": bool(rows), "sha": sha, "sig": "",
           "fromLab": {"link": x.id, "store": snap["lab"]}, "patient": snap.get("patient", {}), "unread": True}
    hr = HealthRecord(person_id=p.id, kind="report", blob=encrypt(rec), file_id=fid, day=rec["date"], by_user=u.id)
    db.add(hr)
    db.flush()
    index_record(db, hr, rec)
    if not x.saved_at:
        x.saved_at, x.saved_household = now(), p.household_id
    db.commit()
    return {"ok": True, "person": p.id, "record": hr.id}


# ------------------------------------------------------------------------------------------------ the lab's side
def _lab(db: Session, u: PartnerUser) -> Store:
    from .labdesk import _lab as f
    return f(db, u)


@lab.get("/sent")
def sent(request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(partner_me)):
    """Signed reports of the last 30 days with what happened to each link, and this week's counts."""
    s = _lab(db, u)
    t0 = now() - 30 * 86400
    vs = db.scalars(select(LabVisit).where(LabVisit.store_id == s.id, LabVisit.status == "signed", LabVisit.t >= t0).order_by(LabVisit.signed_at.desc()).limit(300)).all()
    links = for_visits(db, [v.id for v in vs])
    ups = db.scalars(select(ReportLink).where(ReportLink.store_id == s.id, ReportLink.visit_id == "", ReportLink.revoked == 0, ReportLink.created >= t0).order_by(ReportLink.created.desc()).limit(300)).all()
    rows = []
    for v in vs:
        p = v.patient or {}
        rows.append({"visit": v.id, "name": p.get("name", ""), "phone": ("••••• •" + v.phone[-4:]) if v.phone else "", "tests": [t["name"] for t in v.tests][:4],
                     "signedAt": v.signed_at, "app": bool(v.household_id or v.order_id), "link": link_json(links.get(v.id), request)})
    for x in ups:
        sn = decrypt(x.blob)
        rows.append({"visit": "", "name": sn["patient"].get("name", ""), "phone": ("••••• •" + x.last4) if x.last4 else "", "tests": ["Uploaded PDF"],
                     "signedAt": x.created, "app": False, "link": link_json(x, request)})
    rows.sort(key=lambda z: -(z["signedAt"] or 0))
    wk = now() - 7 * 86400
    L = [z["link"] for z in rows if z["link"] and (z["signedAt"] or 0) >= wk]
    td = time.strftime("%Y-%m-%d")
    rc = len(db.scalars(select(ReportLink.id).where(ReportLink.store_id == s.id, ReportLink.recheck_day >= td)).all())
    return {"rows": rows, "week": {"sent": len(L), "opened": sum(1 for z in L if z["openedAt"]), "saved": sum(1 for z in L if z["savedAt"])}, "recheck": rc}


def note_recheck(db: Session, person_id: str, data: dict, clear: bool = False) -> None:
    """A family set (or removed) a recheck date for a test. If that report came from a lab's link, keep the date on the
    link so the lab can see how many of its patients plan to come back. The lab is shown a count, never who or when."""
    from .models import HealthRecord
    rc = (data or {}).get("recheck") or {}
    rid = str(rc.get("rid") or "")
    if not rid:
        return
    rep = db.get(HealthRecord, rid)
    if not rep or rep.person_id != person_id or rep.kind != "report":
        return
    try:
        lid = ((decrypt(rep.blob) or {}).get("fromLab") or {}).get("link") or ""
    except Exception:
        return
    x = db.get(ReportLink, lid) if lid else None
    if x:
        x.recheck_day = "" if clear else str(data.get("follow") or "")[:10]


@lab.get("/visits/{vid}/link")
def link_of(vid: str, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(partner_me)):
    s = _lab(db, u)
    v = db.get(LabVisit, vid)
    if not v or v.store_id != s.id:
        raise HTTPException(404)
    return {"link": link_json(for_visits(db, [v.id]).get(v.id), request), "lab": s.name, "name": (v.patient or {}).get("name", "")}


@lab.post("/visits/{vid}/link")
def link_again(vid: str, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(partner_me)):
    """A fresh link for a signed report: the old one ended, was locked, or was never made."""
    from .labdesk import _ranges, visit_json
    s = _lab(db, u)
    v = db.get(LabVisit, vid)
    if not v or v.store_id != s.id:
        raise HTTPException(404)
    if v.status != "signed":
        raise HTTPException(409, "Sign the report first.")
    for old in db.scalars(select(ReportLink).where(ReportLink.visit_id == v.id, ReportLink.revoked == 0)).all():
        old.revoked = 1
    db.flush()
    signer = db.get(PartnerUser, v.signed_by)
    x = make(db, s, v, visit_json(db, v, _ranges(db, s.id), {})["rows"], (signer.name if signer else "Pathologist") + (f", Reg. {signer.reg_no}" if signer and signer.reg_no else ""))
    db.commit()
    return {"link": link_json(x, request)}


@lab.get("/links/{lid}/qr.svg")
def qr(lid: str, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(partner_me)):
    import qrcode
    import qrcode.image.svg
    s = _lab(db, u)
    x = db.get(ReportLink, lid)
    if not x or x.store_id != s.id:
        raise HTTPException(404)
    buf = io.BytesIO()
    qrcode.make(f"{_base(request)}/r/{_code(x)}", image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2).save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@lab.post("/links/upload")
async def upload(request: Request, file: UploadFile = File(...), name: str = Form(...), phone: str = Form(""), sex: str = Form(""),
                 db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(partner_me)):
    """A lab that has its own software: its signed PDF and the patient's mobile number make the same link. The values are
    not read here; the page shows the lab's PDF, and the family's app reads it after they save it, with their consent."""
    from . import storage
    limit(request, "rl-upload", 200, 3600)
    s = _lab(db, u)
    data = await file.read(15 * 1024 * 1024 + 1)
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(413, "The file is larger than 15 MB.")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(400, "Please upload the signed report as a PDF.")
    ph = re.sub(r"\D", "", phone)[-10:]
    if phone and len(ph) != 10:
        raise HTTPException(400, "Enter the patient's 10-digit mobile number.")
    nm = re.sub(r"\s+", " ", name).strip()[:80]
    if len(nm) < 2:
        raise HTTPException(400, "Enter the patient's name as printed on the report.")
    fid = new_id("f")
    storage.put(db, s.id, fid, data, "application/pdf", f"{s.name} report.pdf", "partner:" + u.id)
    code = secrets.token_urlsafe(9)
    snap = {"lab": s.name, "area": s.area or s.city or "", "no": "", "date": time.strftime("%Y-%m-%d"), "patient": {"name": nm, "age": "", "sex": sex[:1].upper()},
            "signer": "", "rows": []}
    x = ReportLink(code_hash=_h(code), code_enc=encrypt({"c": code}), store_id=s.id, visit_id="", last4=ph[-4:], blob=encrypt(snap), file_id=fid,
                   expires=now() + DAYS * 86400)
    db.add(x)
    db.commit()
    return {"link": link_json(x, request)}
