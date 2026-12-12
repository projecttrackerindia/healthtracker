"""The partner approval queue (Admin › Partners › Verification): every partner waiting to be checked, in one list.

Three kinds of thing wait here, each already kept by the app and each approved the way it always was:
  store:<id>  a lab, pharmacy or hospital that is not yet verified (onboarding or a self-serve sign-up). Approving
              lists it for families (the same switch as onboarding's Go live and the sign-up check).
  user:<id>   a doctor or pharmacist whose council registration is not yet approved. Still two different admins
              (maker-checker), exactly as Admin › Partners has always required.
  app:<id>    an application from /partner → Apply. Approving creates the store and the owner's sign-in.

What this adds is the part around the decision: the documents in one place, a checks list the admin ticks (kept
with the decision), a required reason for a rejection or a request for more information — which is sent to the
partner by email — and a history of who decided what and when (VerifyDecision, plus the existing audit log)."""
from __future__ import annotations

import re
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .admin import log, me as admin_me
from .db import get_db
from .models import Admin, Audit, PartnerApplication, PartnerUser, Store, StoredFile, VerifyDecision, now

r = APIRouter(prefix="/api/admin/verify")

# What the admin attests to, per kind. Approve is refused until every one is ticked, and the ticks are kept.
MANUAL = {
    "store": [("register", "Licence number found on the regulator's register (drug controller, NABL or clinical establishment)"),
              ("match", "Name and address on the licence match this partner"),
              ("photos", "Shop photos look like a real, working premises")],
    "user": [("register", "Registration number found on the NMC / State Medical or Pharmacy Council register"),
             ("name", "Name on the certificate matches the person"),
             ("doc", "Certificate looks genuine and unedited")],
    "app": [("register", "Licence number found on the regulator's register"),
            ("contact", "Spoke to the contact person on the phone number given")],
}
KIND_WORD = {"lab": "Lab", "pharmacy": "Pharmacy", "hospital": "Hospital", "bloodbank": "Blood bank", "eye": "Eye clinic", "doctor": "Doctor", "pharmacist": "Pharmacist"}


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.localtime())


def _latest(db: Session, subject: str) -> VerifyDecision | None:
    return db.scalar(select(VerifyDecision).where(VerifyDecision.subject == subject).order_by(VerifyDecision.id.desc()).limit(1))


def _decisions(db: Session, subjects: list[str]) -> dict[str, VerifyDecision]:
    out: dict[str, VerifyDecision] = {}
    if not subjects:
        return out
    for d in db.scalars(select(VerifyDecision).where(VerifyDecision.subject.in_(subjects)).order_by(VerifyDecision.id)).all():
        out[d.subject] = d
    return out


def _dj(d: VerifyDecision | None) -> dict | None:
    return {"decision": d.decision, "reason": d.reason, "by": d.by, "t": d.t, "checks": d.checks or []} if d else None


def _state(d: VerifyDecision | None, u: PartnerUser | None = None) -> str:
    """new | second | info | rejected — what the queue shows next to a partner."""
    if d and d.decision == "info":
        return "info"
    if d and d.decision == "reject":
        return "rejected"
    if u is not None and u.verify_by and not u.verified:
        return "second"
    return "new"


# ---- the list ----------------------------------------------------------------------------------------------------------
def _pending(db: Session) -> list[dict]:
    from .onboard import checks
    stores = db.scalars(select(Store).where(Store.verified == False, Store.active == True, Store.kind != "shop").order_by(Store.created)).all()  # noqa: E712
    users = db.scalars(select(PartnerUser).where(PartnerUser.role.in_(("doctor", "pharmacist")), PartnerUser.verified == False,  # noqa: E712
                                                 PartnerUser.active == True).order_by(PartnerUser.created)).all()  # noqa: E712
    apps = db.scalars(select(PartnerApplication).where(PartnerApplication.status == "new").order_by(PartnerApplication.created)).all()
    dec = _decisions(db, [f"store:{s.id}" for s in stores] + [f"user:{u.id}" for u in users] + [f"app:{a.id}" for a in apps])
    sname = {s.id: s for s in db.scalars(select(Store).where(Store.id.in_({u.store_id for u in users}))).all()} if users else {}
    rows = []
    for s in stores:
        ck = checks(db, s)
        d = dec.get(f"store:{s.id}")
        rows.append({"subject": f"store:{s.id}", "type": "store", "kind": s.kind, "kindLabel": KIND_WORD.get(s.kind, s.kind.title()), "name": s.name,
                     "where": ", ".join(x for x in (s.area, s.city) if x), "since": s.created, "state": _state(d), "last": _dj(d),
                     "steps": sum(1 for c in ck if c["done"]), "stepsOf": len(ck), "docs": sum(1 for x in (s.licence, s.gstin) if x) + len(s.photos or []),
                     "selfServe": bool(db.scalar(select(PartnerApplication.id).where(PartnerApplication.store_id == s.id, PartnerApplication.status == "trial").limit(1)))})
    for u in users:
        d = dec.get(f"user:{u.id}")
        st = sname.get(u.store_id)
        rows.append({"subject": f"user:{u.id}", "type": "user", "kind": u.role, "kindLabel": KIND_WORD.get(u.role, u.role.title()), "name": u.name or u.phone,
                     "where": st.name if st else "", "since": u.created, "state": _state(d, u), "last": _dj(d), "firstBy": u.verify_by or "",
                     "docs": int(bool(u.reg_no)) + int(bool(u.reg_doc)), "steps": None, "stepsOf": None})
    for a in apps:
        d = dec.get(f"app:{a.id}")
        rows.append({"subject": f"app:{a.id}", "type": "app", "kind": a.kind, "kindLabel": KIND_WORD.get(a.kind, a.kind.title()) + " · application", "name": a.name,
                     "where": ", ".join(x for x in (a.area, a.city) if x), "since": a.created, "state": _state(d), "last": _dj(d),
                     "docs": sum(1 for x in (a.licence, a.gstin) if x), "steps": None, "stepsOf": None})
    return rows


@r.get("")
def queue(tab: str = "review", a: Admin = Depends(admin_me), db: Session = Depends(get_db, scope="function")):
    rows = _pending(db)
    t = now()
    for x in rows:
        x["waitingDays"] = max(0, (t - (x["since"] or t)) // 86400)
    counts = {"review": sum(1 for x in rows if x["state"] in ("new", "second")), "info": sum(1 for x in rows if x["state"] == "info"),
              "rejected": sum(1 for x in rows if x["state"] == "rejected")}
    if tab == "history":
        hist = db.scalars(select(VerifyDecision).where(VerifyDecision.t > t - 90 * 86400).order_by(VerifyDecision.id.desc()).limit(300)).all()
        return {"counts": counts, "rows": [], "history": [{"subject": h.subject, "name": h.name, **_dj(h)} for h in hist]}
    want = {"review": ("new", "second"), "info": ("info",), "rejected": ("rejected",)}.get(tab, ("new", "second"))
    shown = sorted((x for x in rows if x["state"] in want), key=lambda x: (x["state"] != "second", x["since"] or 0))
    return {"counts": counts, "rows": shown}


# ---- one partner: documents, checks, history ---------------------------------------------------------------------------
def _parse(subject: str) -> tuple[str, str]:
    m = re.fullmatch(r"(store|user|app):([A-Za-z0-9_-]{1,40})", subject or "")
    if not m:
        raise HTTPException(404, "Not in the queue")
    return m.group(1), m.group(2)


def _load(db: Session, subject: str):
    kind, sid = _parse(subject)
    obj = db.get({"store": Store, "user": PartnerUser, "app": PartnerApplication}[kind], sid)
    if not obj or (kind == "user" and obj.role not in ("doctor", "pharmacist")):
        raise HTTPException(404, "Not in the queue")
    return kind, obj


def _doc(label: str, value, kind: str = "text", **k) -> dict:
    return {"label": label, "value": value if value not in (None, "") else "", "kind": kind, **k}


def _store_detail(db: Session, s: Store) -> dict:
    from .onboard import checks, exp_of
    p = s.profile or {}
    exp = exp_of(p)
    ck = checks(db, s)
    licname = {"pharmacy": "Drug licence no.", "lab": "Licence / NABL no.", "hospital": "Clinical establishment reg. no."}.get(s.kind, "Licence no.")
    docs = [_doc(licname, s.licence), _doc("Licence valid until", exp, "date", bad=bool(exp) and exp < _today()),
            _doc("GSTIN", s.gstin), _doc("Clinical establishment registration", p.get("establishmentReg", "")) if s.kind != "pharmacy" else None,
            _doc("Signing pathologist", " · ".join(x for x in (p.get("pathologist", ""), p.get("pathologistReg", "")) if x)) if s.kind == "lab" else None,
            _doc("Owner", " · ".join(x for x in (p.get("ownerName", ""), p.get("ownerPhone", ""), s.owner_email) if x)),
            _doc("Payout bank", " · ".join(x for x in (p.get("bankHolder", ""), p.get("bankName", ""), p.get("bankIfsc", ""), ("•••• " + p["bankLast4"]) if p.get("bankLast4") else "") if x)),
            _doc("Partner agreement", f"Accepted (version {(p.get('agreement') or {}).get('v')})" if (p.get("agreement") or {}).get("v") else "")]
    docs = [d for d in docs if d]
    files = [{"label": x.get("label") or x.get("slot"), "url": f"/api/admin/onboard/{s.id}/photos/{x.get('id')}", "mime": "image/jpeg", "t": x.get("t"),
              "note": (f"taken {x['far']} m from the shop's pin" if x.get("far") and x["far"] > 300 else "")} for x in (s.photos or [])]
    files.sort(key=lambda f: 0 if "icence" in (f["label"] or "") else 1)
    team = db.scalars(select(PartnerUser).where(PartnerUser.store_id == s.id, PartnerUser.role.in_(("doctor", "pharmacist")))).all()
    hard = [{"key": "details", "label": "Name, address, PIN, phone and owner email", "ok": ck[0]["done"], "detail": ", ".join(ck[0]["missing"]), "hard": True},
            {"key": "licence", "label": "Licence number, valid-until date and GSTIN", "ok": ck[2]["done"], "detail": ", ".join(ck[2]["missing"]), "hard": True},
            {"key": "pin", "label": "Location on the map", "ok": s.lat is not None and s.lng is not None and not (s.lat == 0 and s.lng == 0), "detail": "", "hard": True}]
    soft = [{"key": f"step{c['step']}", "label": c["name"], "ok": c["done"], "detail": ", ".join(c["missing"]), "hard": False} for c in ck if c["step"] not in (1, 3)]
    return {"type": "store", "kind": s.kind, "kindLabel": KIND_WORD.get(s.kind, s.kind), "name": s.name, "where": ", ".join(x for x in (s.address, s.area, s.city, s.pin) if x),
            "phone": s.phone, "email": s.owner_email, "since": s.created, "lat": s.lat, "lng": s.lng,
            "docs": docs, "files": files, "auto": hard + soft,
            "team": [{"name": u.name, "role": u.role, "regNo": u.reg_no, "verified": u.verified, "subject": f"user:{u.id}"} for u in team],
            "onboardingLeft": [c["name"] for c in ck if not c["done"]]}


def _user_detail(db: Session, u: PartnerUser) -> dict:
    s = db.get(Store, u.store_id)
    f = db.get(StoredFile, ("pcred_" + u.store_id, u.reg_doc)) if u.reg_doc else None
    edited = (f.name or "").split("possibly edited: ", 1)[1] if f and "possibly edited: " in (f.name or "") else ""
    council = "State Pharmacy Council" if u.role == "pharmacist" else "NMC / State Medical Council"
    files = [{"label": "Registration certificate", "url": f"/api/admin/stores/{u.store_id}/users/{u.id}/certificate", "mime": f.mime if f else "",
              "note": ("Possibly edited: " + edited) if edited else ""}] if f else []
    expired = bool(u.reg_expiry) and u.reg_expiry < _today()
    return {"type": "user", "kind": u.role, "kindLabel": KIND_WORD.get(u.role, u.role), "name": u.name or u.phone, "where": s.name if s else "",
            "phone": u.phone, "email": "" if (u.email or "").endswith(".invalid") else u.email, "since": u.created,
            "docs": [_doc(f"{council} registration no.", u.reg_no), _doc("Registration valid until", u.reg_expiry, "date", bad=expired),
                     _doc("Specialty", u.specialty) if u.role == "doctor" else None, _doc("Works at", f"{s.name} · {KIND_WORD.get(s.kind, s.kind)}" if s else "")],
            "files": files, "firstBy": u.verify_by or "",
            "auto": [{"key": "regno", "label": "Registration number given", "ok": len((u.reg_no or "").strip()) >= 4, "detail": "", "hard": True},
                     {"key": "cert", "label": "Certificate uploaded", "ok": bool(u.reg_doc), "detail": "They add it from the partner portal.", "hard": True},
                     {"key": "expiry", "label": "Valid-until date, not expired", "ok": bool(u.reg_expiry) and not expired,
                      "detail": "expired" if expired else "" if u.reg_expiry else "add the date below", "hard": True},
                     {"key": "unedited", "label": "No signs of editing in the file", "ok": not edited, "detail": edited, "hard": False}]}


def _app_detail(db: Session, ap: PartnerApplication) -> dict:
    return {"type": "app", "kind": ap.kind, "kindLabel": KIND_WORD.get(ap.kind, ap.kind) + " · application", "name": ap.name,
            "where": ", ".join(x for x in (ap.address, ap.area, ap.city, ap.pin) if x), "phone": ap.phone, "email": ap.email, "since": ap.created,
            "lat": ap.lat, "lng": ap.lng,
            "docs": [_doc("Licence no.", ap.licence), _doc("GSTIN", ap.gstin), _doc("Services", ap.services), _doc("Contact person", ap.contact), _doc("Note", ap.note)],
            "files": [],
            "auto": [{"key": "licence", "label": "Licence number given", "ok": bool(ap.licence), "detail": "", "hard": True},
                     {"key": "pin", "label": "Location set", "ok": ap.lat is not None and ap.lng is not None, "detail": "set it below", "hard": True},
                     {"key": "gstin", "label": "GSTIN given", "ok": bool(ap.gstin), "detail": "", "hard": False}]}


def _history(db: Session, subject: str, ids: list[str]) -> list[dict]:
    rows = [{"t": d.t, "who": d.by, "what": d.decision, "reason": d.reason, "checks": d.checks or []}
            for d in db.scalars(select(VerifyDecision).where(VerifyDecision.subject == subject).order_by(VerifyDecision.id.desc()).limit(50)).all()]
    # what the rest of the admin console did to the same partner (onboarding, the two-admin approval, sign-up checks)
    for i in ids:
        for x in db.scalars(select(Audit).where(Audit.what.like(f"%{i}%"), ~Audit.what.like("verify.%")).order_by(Audit.id.desc()).limit(20)).all():
            rows.append({"t": x.t, "who": x.who, "what": x.what, "reason": (x.detail or "")[:200], "checks": [], "audit": True})
    return sorted(rows, key=lambda x: -(x["t"] or 0))[:60]


@r.get("/{subject}")
def one(subject: str, a: Admin = Depends(admin_me), db: Session = Depends(get_db, scope="function")):
    kind, obj = _load(db, subject)
    d = (_store_detail if kind == "store" else _user_detail if kind == "user" else _app_detail)(db, obj)
    last = _latest(db, subject)
    d.update({"subject": subject, "state": _state(last, obj if kind == "user" else None), "last": _dj(last),
              "manual": [{"key": k, "label": v} for k, v in MANUAL[kind]], "history": _history(db, subject, [obj.id]),
              "decided": (kind == "store" and obj.verified) or (kind == "user" and obj.verified) or (kind == "app" and obj.status != "new")})
    d["canApprove"] = all(c["ok"] for c in d["auto"] if c["hard"]) and not d["decided"] and not (kind == "user" and obj.verify_by == a.email)
    log(db, a.email, f"verify.view {subject}")
    return d


# ---- decide ------------------------------------------------------------------------------------------------------------
class DecideIn(BaseModel):
    decision: str                  # approve | reject | info
    reason: str = ""
    checked: list[str] = []
    regExpiry: str = ""            # a doctor or pharmacist: set the valid-until date in the same step, if it is missing
    lat: float | None = None       # an application: its location, if it is missing
    lng: float | None = None


def _tell(db: Session, kind: str, obj, subject: str, text: str) -> int:
    """The partner hears it from us by email: the store's owner and sign-ins, or the applicant. Returns how many."""
    from . import messaging
    from .partner import alert_store
    if kind == "store":
        return alert_store(db, obj.id, subject, text)
    if kind == "user":
        n = 0
        if obj.email and not obj.email.endswith(".invalid"):
            n += int(bool(messaging.mail(obj.email, f"[Urban Health] {subject}", text + "\n\nOpen the partner portal: https://urbanhealth.in/partner")))
        s = db.get(Store, obj.store_id)
        if s and s.owner_email and s.owner_email.lower() != (obj.email or "").lower():
            n += int(bool(messaging.mail(s.owner_email, f"[Urban Health] {subject}", text + "\n\nOpen the partner portal: https://urbanhealth.in/partner")))
        return n
    return int(bool(messaging.mail(obj.email, f"[Urban Health] {subject}", text + "\n\nQuestions: partner@urbanhealth.in")))


def _record(db: Session, a: Admin, subject: str, name: str, decision: str, reason: str, checks: list[str]) -> None:
    db.add(VerifyDecision(subject=subject, name=name[:160], decision=decision, reason=reason[:600], checks=checks or None, by=a.email))
    log(db, a.email, f"verify.{decision} {subject}", (name + (" · " + reason if reason else ""))[:4000])


@r.post("/{subject}/decide")
def decide(subject: str, body: DecideIn, a: Admin = Depends(admin_me), db: Session = Depends(get_db, scope="function")):
    kind, obj = _load(db, subject)
    reason = re.sub(r"[\x00-\x08\x0b-\x1f<>]", "", body.reason or "").strip()[:600]
    name = obj.name or getattr(obj, "phone", "") or subject
    what = {"store": KIND_WORD.get(getattr(obj, "kind", ""), "partner").lower(), "user": "registration", "app": "application"}[kind]
    if body.decision in ("reject", "info"):
        if len(reason) < 5:
            raise HTTPException(400, "Write the reason. The partner is sent it word for word." if body.decision == "reject" else "Write what you need from them. The partner is sent it word for word.")
        if body.decision == "reject":
            if kind == "store":
                if obj.verified:
                    raise HTTPException(409, "This partner is already live. Pause it from Partners instead.")
                obj.active, obj.verified = False, False
                _review(obj, "rejected", reason, a.email)
            elif kind == "user":
                obj.verified, obj.verify_by = False, ""
            else:
                if obj.status != "new":
                    raise HTTPException(409, "This application was already decided.")
                obj.status, obj.decided_by, obj.decided_at = "declined", a.email, now()
                obj.note = (obj.note + f"\n[declined] {reason}").strip()[:2000]
            subj = f"We could not verify {name}" if kind != "user" else f"Your registration was not approved, {name}"
            text = (f"Hello,\n\nWe checked the {what} for {name} and could not approve it.\n\nReason: {reason}\n\n"
                    "If something was wrong or has changed, update it in the partner portal (or reply to this email) and we will check again.")
        else:
            if kind == "store":
                _review(obj, "info", reason, a.email)
            subj = f"We need a little more to verify {name}"
            text = (f"Hello,\n\nWe are checking the {what} for {name} and need one more thing before we can approve it:\n\n{reason}\n\n"
                    "Add it in the partner portal, or reply to this email.")
        _record(db, a, subject, name, body.decision, reason, body.checked)
        sent = _tell(db, kind, obj, subj, text)
        return {"ok": True, "state": "rejected" if body.decision == "reject" else "info", "emailed": sent}

    if body.decision != "approve":
        raise HTTPException(400, "decision is approve, reject or info")
    need = [k for k, _ in MANUAL[kind] if k not in set(body.checked or [])]
    if need:
        raise HTTPException(400, "Tick every check before approving: " + "; ".join(dict(MANUAL[kind])[k] for k in need))

    if kind == "store":
        d = _store_detail(db, obj)
        miss = [c for c in d["auto"] if c["hard"] and not c["ok"]]
        if miss:
            raise HTTPException(409, "Not ready: " + "; ".join(f"{c['label']}" + (f" ({c['detail']})" if c["detail"] else "") for c in miss))
        if obj.verified:
            raise HTTPException(409, "Already verified.")
        obj.verified, obj.active = True, True
        if not d["onboardingLeft"]:
            obj.step = 7
        _review(obj, "approved", reason, a.email)
        for ap in db.scalars(select(PartnerApplication).where(PartnerApplication.store_id == obj.id, PartnerApplication.status == "trial")).all():
            ap.status, ap.decided_by, ap.decided_at = "approved", a.email, now()
        from .booking import notify_area
        notify_area(db, obj)
        _record(db, a, subject, name, "approve", reason, body.checked)
        sent = _tell(db, kind, obj, f"{name} is verified on Urban Health",
                     f"Hello,\n\n{name} is verified. Families near you can now find you and book on Urban Health."
                     + (f"\n\nStill to finish in the partner portal: {', '.join(d['onboardingLeft'])}." if d["onboardingLeft"] else ""))
        return {"ok": True, "state": "approved", "emailed": sent, "left": d["onboardingLeft"]}

    if kind == "user":
        if obj.verified:
            raise HTTPException(409, "Already approved.")
        if body.regExpiry and not obj.reg_expiry:
            if not re.fullmatch(r"20\d\d-\d\d-\d\d", body.regExpiry):
                raise HTTPException(400, "Use a date like 2028-03-31.")
            obj.reg_expiry = body.regExpiry
        from .admin import DoctorVerifyIn, partner_user_verify
        partner_user_verify(obj.store_id, obj.id, DoctorVerifyIn(verified=True), a, db)    # the two-admin rule lives there
        final = bool(obj.verified)
        _record(db, a, subject, name, "approve" if final else "approve1", reason, body.checked)
        sent = 0
        if final:
            sent = _tell(db, kind, obj, f"Your registration is approved, {name}",
                         f"Hello {name},\n\nTwo of our team checked your council registration ({obj.reg_no}) and approved it. "
                         + ("You can now check prescriptions in the partner portal." if obj.role == "pharmacist" else "Families now see a verified tick on your profile."))
        return {"ok": True, "state": "approved" if final else "second", "emailed": sent, "firstBy": obj.verify_by}

    # an application: the store and the owner's sign-in are created as they always were
    if obj.status != "new":
        raise HTTPException(409, "This application was already decided.")
    if body.lat is not None and body.lng is not None:
        if not (-90 <= body.lat <= 90 and -180 <= body.lng <= 180):
            raise HTTPException(400, "That location is off the map.")
        obj.lat, obj.lng = body.lat, body.lng
    if not obj.licence:
        raise HTTPException(409, "Not ready: the application has no licence number.")
    from .network import DecideIn as _NetIn, approve as _approve
    out = _approve(obj.id, _NetIn(verified=True, note=reason), a, db)
    _record(db, a, subject, name, "approve", reason, body.checked)
    return {"ok": True, "state": "approved", "storeId": out.get("storeId"), "email": out.get("email"), "tempPassword": out.get("tempPassword"), "emailed": int(bool(out.get("emailed")))}


def _review(s: Store, state: str, reason: str, by: str) -> None:
    """The latest verification answer, kept on the store so the partner portal can show it next to the checklist."""
    from sqlalchemy.orm.attributes import flag_modified
    p = dict(s.profile or {})
    p["review"] = {"state": state, "reason": reason, "t": now(), "by": "Urban Health"}
    s.profile = p
    flag_modified(s, "profile")
