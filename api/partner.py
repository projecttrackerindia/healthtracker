"""Partner portal API (/api/partner): the lab, pharmacy or hospital side of Urban Health.

A partner user signs in (signed HttpOnly cookie, like admin), sees the orders / bookings / visit requests for their store,
moves them through their statuses, uploads lab reports (encrypted into the family's document store, S3-backed), reads a
prescription the family chose to share, keeps the price list and store profile current, and messages the family.
Every change writes a Notice (and a push) to the family, so it shows up in the app within a minute.
"""
from __future__ import annotations

import os
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import Response as RawResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import storage
from .fieldcrypt import email_key, phone_key
from .db import get_db
from .inbox import appt_json, msg_json, notify
from .models import Appointment, Household, LabTest, Message, Order, PartnerUser, Store, StoreItem, StoredFile, now
from .routes import STEPS_LAB, STEPS_MED, order_json
from .security import check_pw, hash_pw, needs_rehash, sign, verify
from .seed import CATALOG, TESTS

r = APIRouter(prefix="/api/partner")
COOKIE = "dk_partner"
NEXT_MED = {"placed": ["checking", "cancelled"], "checking": ["packing", "cancelled"], "packing": ["out", "cancelled"], "out": ["delivered"], "delivered": [],
            "return_requested": ["returned", "refunded", "delivered"], "returned": ["refunded"], "refunded": [], "cancelled": []}
# A lab booking now has a person attached to it, so the walk from "confirmed" to "collected" is no longer one
# step. "assigned" names a technician; "en_route" is them setting off, which is what turns the family's live
# map on; "arrived" freezes it. Going straight from confirmed to collected is still allowed, because a family
# that walks into the lab never had a technician travelling to them.
NEXT_LAB = {"placed": ["confirmed", "cancelled"], "confirmed": ["assigned", "collected", "cancelled"],
            "assigned": ["en_route", "collected", "cancelled"], "en_route": ["arrived", "collected", "cancelled"],
            "arrived": ["collected", "cancelled"], "collected": ["processing"], "processing": ["ready"], "ready": [],
            "return_requested": ["processing", "refunded", "ready"], "refunded": [], "cancelled": []}
LABEL = dict(STEPS_MED + STEPS_LAB + [("cancelled", "Cancelled"), ("return_requested", "Return requested"), ("returned", "Returned"), ("refunded", "Refunded")])
ACTION = {"assigned": "Assign a technician", "en_route": "On the way", "arrived": "At the door", "checking": "Start checking", "packing": "Packed", "out": "Out for delivery", "delivered": "Delivered", "confirmed": "Confirm booking", "collected": "Sample collected",
          "processing": "In the lab", "ready": "Report ready", "cancelled": "Cancel", "returned": "Return received", "refunded": "Refund done"}


def alert_store(db: Session, store_id: str, subject: str, text: str) -> int:
    """Tell the store by email (owner address + every active sign-in) — they are not in the portal all day."""
    from . import messaging
    s = db.get(Store, store_id)
    if not s:
        return 0
    tos = {u.email for u in db.scalars(select(PartnerUser).where(PartnerUser.store_id == store_id, PartnerUser.active == True)).all()}  # noqa: E712
    if s.owner_email:
        tos.add(s.owner_email.strip().lower())
    n = 0
    for t in tos:
        if messaging.mail(t, f"[Urban Health] {subject}", text + "\n\nOpen the partner portal: https://urbanhealth.in/partner"):
            n += 1
    return n


def me(request: Request, db: Session = Depends(get_db, scope="function")) -> PartnerUser:
    p = verify(request.cookies.get(COOKIE))
    if not p or p.get("k") != "partner":
        raise HTTPException(401, "login required")
    u = db.get(PartnerUser, p.get("id"))
    if not u or not u.active or int(p.get("e") or 0) != int(u.session_epoch or 0):
        raise HTTPException(401, "login required")
    if p.get("pin"):
        # A PIN session from the hospital desk: only the APIs the desk uses, and only from the approved PC it
        # started on (the desk sends that PC's token on every call). Everything else needs the password.
        path = request.url.path
        if not (path in DESK_EXACT or path.startswith(DESK_PATHS)):
            raise HTTPException(401, "Sign in with your password to use the partner portal.")
        from .hosdesk import device_ok
        if not device_ok(db, request.headers.get("x-desk-device"), u, p.get("d")):
            raise HTTPException(401, "This desk sign-in works only on the PC it was made on.")
    return u


# What a desk PIN session may call: the desk itself, the queue and doctor's console, token payments and vitals,
# the AI switches screen and the hall TV link. Keep this in step with the api() calls in desk/index.html.
DESK_PATHS = ("/api/partner/hos/", "/api/partner/queue", "/api/partner/clinic/tokens/", "/api/partner/ai")
DESK_EXACT = ("/api/partner/me", "/api/partner/board-token")


def my_store(db: Session, u: PartnerUser) -> Store:
    s = db.get(Store, u.store_id)
    if not s or not s.active:
        raise HTTPException(403, "This store is not active. Contact partner@urbanhealth.in.")
    return s


def phone10(v: str | None) -> str:
    """The last ten digits, which is the part of an Indian mobile number that identifies it whether it was
    typed bare, with +91, with a leading 0, or with spaces in it."""
    return "".join(c for c in (v or "") if c.isdigit())[-10:]


def find_user(db: Session, ident: str) -> PartnerUser | None:
    """Who is signing in. A phlebotomist between houses remembers their phone number, not an email address the
    lab invented for them, so an identifier without an "@" is matched against the phone instead. The phone is
    kept unique among active sign-ins when one is added, so this cannot match two people."""
    ident = (ident or "").strip().lower()
    if not ident:
        return None
    if "@" in ident:
        return db.scalar(select(PartnerUser).where(PartnerUser.email_ix == email_key(ident)))
    digits = phone10(ident)
    if len(digits) < 10:
        return None
    rows = db.scalars(select(PartnerUser).where(PartnerUser.active == True,
                                                PartnerUser.phone_ix == phone_key(digits)).limit(20)).all()  # noqa: E712
    hits = [u for u in rows if phone10(u.phone) == digits]
    return hits[0] if len(hits) == 1 else None


class Login(BaseModel):
    email: str
    password: str
    totp: str = ""
    enrol: str = ""


def _partner_totp(db: Session, u: PartnerUser, body: "Login") -> None:
    """Every partner sign-in (doctors, pharmacists, lab and shop staff all see family health details) needs the
    authenticator app. Same flow as admins: first sign-in enrols, every later one asks for a fresh code."""
    from . import totp
    from .security import sign as _sign, verify as _verify
    if not totp.required() and not u.totp_secret:
        return
    if u.totp_secret:
        if not body.totp:
            raise HTTPException(428, {"needTotp": True})
        st = totp.verify(totp.unseal(u.totp_secret), body.totp, u.totp_step or 0)
        if not st:
            raise HTTPException(401, "That code didn't match. Use the newest code in your authenticator app.")
        u.totp_step = st
        return
    if body.enrol and body.totp:
        d = _verify(body.enrol)
        if not d or d.get("t") != "ptotp" or d.get("id") != u.id or now() - int(d.get("at") or 0) > 900:
            raise HTTPException(400, "That set-up expired. Sign in again to get a new code to scan.")
        sec = totp.unseal(d["s"])
        st = totp.verify(sec, body.totp)
        if not st:
            raise HTTPException(401, "That code didn't match. Check your phone's time is automatic, then try the newest code.")
        u.totp_secret, u.totp_step = totp.seal(sec), st
        return
    sec = totp.new_secret()
    acct = u.email if not u.email.endswith(".invalid") else (u.phone or u.name)
    raise HTTPException(428, {"enrolTotp": True, "secret": sec, "qr": totp.qr_svg(totp.uri(sec, acct, "Urban Health Partner")), "uri": totp.uri(sec, acct, "Urban Health Partner"),
                              "enrol": _sign({"t": "ptotp", "id": u.id, "s": totp.seal(sec), "at": now()})})


@r.post("/login")
def login(body: Login, request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    from .auth import clear as rl_clear, fail as rl_fail, guard as rl_guard

    rl_guard(request, "partner-login", 8, 900)
    u = find_user(db, body.email)
    if u and (u.locked_until or 0) > now():
        raise HTTPException(423, f"This sign-in is locked after too many wrong passwords. Try again in {((u.locked_until or 0) - now()) // 60 + 1} min, or ask Urban Health to unlock it.")
    if u and u.invite_hash and not u.pw_hash:
        raise HTTPException(401, "Finish setting up first: open the link we sent you by SMS or email.")
    if not u or not u.active or not u.pw_hash or not check_pw(body.password, u.pw_hash):
        rl_fail(request, "partner-login", 900)
        if u:
            u.fails = (u.fails or 0) + 1
            if u.fails >= 10:
                u.locked_until = now() + 900
            db.commit()
        raise HTTPException(401, "Wrong email, mobile number or password.")
    _partner_totp(db, u, body)
    rl_clear(request, "partner-login")
    if needs_rehash(u.pw_hash):
        u.pw_hash = hash_pw(body.password)     # upgrade older, lighter hashes on the first good sign-in
    u.last_login, u.fails, u.locked_until = now(), 0, 0
    u.last_device = (request.headers.get("user-agent") or "")[:80]
    response.set_cookie(COOKIE, sign({"id": u.id, "k": "partner", "e": int(u.session_epoch or 0)}), httponly=True, samesite="strict", secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https", max_age=12 * 3600, path="/")
    return me_json(db, u)


def _session(request: Request, response: Response, db: Session, u: PartnerUser) -> dict:
    u.last_login, u.fails, u.locked_until = now(), 0, 0
    u.last_device = (request.headers.get("user-agent") or "")[:80]
    response.set_cookie(COOKIE, sign({"id": u.id, "k": "partner", "e": int(u.session_epoch or 0)}), httponly=True, samesite="strict",
                        secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https", max_age=12 * 3600, path="/")
    return me_json(db, u)


# ---- sign in with a one-time code (13 Dec 2026) ------------------------------------------------------------------------
# A technician between houses or a pharmacist at the counter often signs in on a shared phone and does not remember a
# password. They type their mobile number (or email) and get a 6-digit code: by WhatsApp to the mobile when mobile codes are
# on, otherwise to the email on the sign-in. The authenticator app step still applies to anyone who has one.
class CodeStart(BaseModel):
    id: str


class CodeVerify(BaseModel):
    flow: str
    code: str
    totp: str = ""
    enrol: str = ""


@r.post("/login/code")
def login_code(body: CodeStart, request: Request, db: Session = Depends(get_db, scope="function")):
    from . import messaging
    from .auth import limit, masked, new_flow, send_code
    limit(request, "partner-code", 8, 900)
    u = find_user(db, body.id)
    ok = u is not None and u.active and not (u.invite_hash and not u.pw_hash) and (u.locked_until or 0) <= now()
    real_mail = (u.email or "") if ok and not (u.email or "").endswith(".invalid") else ""
    by_phone = "@" not in (body.id or "") and messaging.phone_codes() and messaging.sms_mode() != "firebase" and ok and bool(u.phone)
    kind, target = ("phone", u.phone) if by_phone else ("email", real_mail)
    f = new_flow(db, "pcode", 10, user_id=u.id if ok and target else "", data={"kind": kind, "target": target})
    out = send_code(request, db, target, kind, "partner") if ok and target else {}
    # the same answer whether or not the sign-in exists, so the form cannot be used to test numbers
    sent = ("WhatsApp on " + masked("phone", target)) if kind == "phone" and target else "the email on this sign-in"
    return {"flow": f.id, "sentTo": sent, "channel": kind, **{k: v for k, v in out.items() if k == "demo"}}


@r.post("/login/code/verify")
def login_code_verify(body: CodeVerify, request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    from .auth import FlowCode, get_flow, limit, verify_code
    limit(request, "partner-code-verify", 20, 900)
    f = get_flow(db, body.flow, "pcode")
    if not f.user_id:
        raise HTTPException(400, "That code is not right. Ask for a new one.")
    d = f.data or {}
    verify_code(db, d.get("target", ""), "partner", FlowCode(flow=body.flow, code=body.code))
    u = db.get(PartnerUser, f.user_id)
    if not u or not u.active:
        raise HTTPException(401, "This sign-in is turned off. Ask your store owner.")
    _partner_totp(db, u, Login(email="", password="", totp=body.totp, enrol=body.enrol))
    db.delete(f)
    return _session(request, response, db, u)


@r.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


def _review_for(db: Session, u: PartnerUser) -> dict | None:
    """A doctor's or pharmacist's latest answer from the approval queue, when it asks something of them."""
    if u.role not in ("doctor", "pharmacist") or u.verified:
        return None
    from .models import VerifyDecision
    d = db.scalar(select(VerifyDecision).where(VerifyDecision.subject == f"user:{u.id}").order_by(VerifyDecision.id.desc()).limit(1))
    return {"state": "rejected" if d.decision == "reject" else "info", "reason": d.reason, "t": d.t} if d and d.decision in ("reject", "info") else None


def me_json(db: Session, u: PartnerUser) -> dict:
    s = db.get(Store, u.store_id)
    open_orders = db.scalar(select(func.count(Order.id)).where(Order.store_id == u.store_id, Order.status.notin_(("delivered", "ready", "cancelled", "refunded", "returned")))) or 0
    pending_appts = db.scalar(select(func.count(Appointment.id)).where(Appointment.store_id == u.store_id, Appointment.status == "requested")) or 0
    unread = db.scalar(select(func.count(Message.id)).where(Message.store_id == u.store_id, Message.sender == "family", Message.read_partner == False)) or 0  # noqa: E712
    return {"user": {"id": u.id, "name": u.name, "email": "" if u.email.endswith(".invalid") else u.email,
                     "phone": u.phone, "role": u.role, "mustChange": u.must_change,
                     "rating": u.rating or 0, "ratingN": u.rating_n or 0, "regNo": u.reg_no or "", "specialty": getattr(u, "specialty", "") or "", "languages": u.languages or "", "fee": getattr(u, "fee", 0) or 0, "videoFee": getattr(u, "video_fee", 0) or 0,
                     "verified": bool(u.verified), "regDoc": bool(u.reg_doc), "regExpiry": u.reg_expiry or "", "totp": bool(u.totp_secret),
                     "review": _review_for(db, u)},
            "store": {"id": s.id, "kind": s.kind, "name": s.name, "campus": (s.profile or {}).get("campus") or ("" if s.kind != "hospital" else s.id), "verified": s.verified, "active": s.active, "address": s.address, "area": s.area, "city": s.city, "phone": s.phone,
                      "lat": s.lat, "lng": s.lng,
                      "hours": s.hours, "open24": s.open_24h, "licence": s.licence, "rating": s.rating, "ratingN": s.rating_n, "homeCollection": s.home_collection,
                      "collectionFee": s.collection_fee, "delivery": s.delivery, "deliveryFee": s.delivery_fee, "freeAbove": s.free_above, "etaMin": s.eta_min, "discount": s.discount_pct, "distributor": (s.profile or {}).get("distributor", ""), "sos": (s.profile or {}).get("sos", True) is not False,
                      "hostState": _host_state(db, s)} if s else None,
            "counts": {"openOrders": open_orders, "pendingAppointments": pending_appts, "unreadMessages": unread,
                       # samples in the lab still waiting for their report (the lab's Reports badge)
                       "reportsDue": (db.scalar(select(func.count(Order.id)).where(Order.store_id == u.store_id, Order.kind == "lab",
                                                                               Order.status.in_(("collected", "processing")))) or 0) if s and s.kind in ("lab", "hospital") else 0,
                       "unitRequests": _unit_new(db, s) if s and s.kind == "bloodbank" else 0}}


def _host_state(db: Session, s: Store) -> str:
    if s.kind not in ("pharmacy", "lab"):
        return ""
    from .host import state
    return state(db, s)


def _unit_new(db: Session, s: Store) -> int:
    from .models import UnitRequest
    return db.scalar(select(func.count(UnitRequest.id)).where(UnitRequest.to_store == s.id, UnitRequest.status == "new")) or 0


@r.get("/me")
def who(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    return me_json(db, u)


class PwIn(BaseModel):
    current: str
    new: str


@r.post("/password")
def password(body: PwIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    if not check_pw(body.current, u.pw_hash):
        raise HTTPException(400, "Current password is wrong.")
    if len(body.new) < 10:
        raise HTTPException(400, "Use at least 10 characters.")
    u.pw_hash, u.must_change = hash_pw(body.new), False
    return {"ok": True}


class RegIn(BaseModel):
    regNo: str


@r.post("/my-registration")
def my_registration(body: RegIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """A pharmacy owner who is themselves the registered pharmacist records their own number here. It is set
    once by the person it belongs to and is shown beside every prescription they sign off."""
    if u.role not in ("owner", "pharmacist"):
        raise HTTPException(403, "Only a pharmacist records a registration number.")
    reg = body.regNo.strip().upper()[:40]
    if len(reg) < 4:
        raise HTTPException(400, "Enter your State Pharmacy Council registration number.")
    if reg != (u.reg_no or ""):
        u.verified, u.verify_by = False, ""   # a new number is checked again before it signs anything off
    u.reg_no = reg
    return {"ok": True, "regNo": reg}


class LangIn(BaseModel):
    languages: list[str] = []


LANGS = ("English", "Tamil", "Telugu", "Hindi", "Kannada", "Malayalam", "Marathi", "Bengali", "Gujarati", "Odia", "Punjabi", "Urdu")


@r.post("/my-languages")
def my_languages(body: LangIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """The languages a doctor consults in, shown to families when they choose a doctor."""
    if u.role != "doctor":
        raise HTTPException(403, "Only a doctor sets consulting languages.")
    u.languages = ", ".join(x for x in LANGS if x in body.languages)
    return {"ok": True, "languages": u.languages}


class FeeIn(BaseModel):
    fee: int = 0
    videoFee: int = 0


@r.post("/my-fee")
def my_fee(body: FeeIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """The OP and video consultation fee, shown to families before they book."""
    if u.role != "doctor":
        raise HTTPException(403, "Only a doctor sets a consultation fee.")
    u.fee, u.video_fee = max(0, min(50000, int(body.fee or 0))), max(0, min(50000, int(body.videoFee or 0)))
    return {"ok": True, "fee": u.fee, "videoFee": u.video_fee}


class AgreeIn(BaseModel):
    accept: bool
    name: str


@r.get("/agreement")
def agreement(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    from .onboard import AGREEMENT_VERSION
    st = db.get(Store, u.store_id)
    got = (st.profile or {}).get("agreement") or {}
    return {"version": AGREEMENT_VERSION, "accepted": got.get("v") == AGREEMENT_VERSION, "at": got.get("at"), "by": got.get("name"),
            "canSign": u.role == "owner", "points": [
                "You hold a valid licence for everything you sell or test, and you tell us before it lapses.",
                "A registered pharmacist checks every prescription before anything is packed. Habit-forming medicines are never sold through Urban Health.",
                "You bill the family directly. Urban Health connects you to them and charges you the agreed fee per completed order.",
                "Family health details you see are used only to fulfil that order, are never copied or shared, and are handled under the DPDP Act.",
                "Either side can end this with 30 days' notice; orders already accepted are completed."],
            "note": "Summary of the partner agreement. The full text is shared by Urban Health and reviewed by both sides' legal advisers."}


@r.post("/agreement")
def agreement_sign(body: AgreeIn, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """The owner accepts the current agreement by typing their full name: who, when, from where and which version
    are kept with the partner, and the acceptance shows in the admin panel's onboarding checklist."""
    from .auth import client_ip
    from .onboard import AGREEMENT_VERSION
    if u.role != "owner":
        raise HTTPException(403, "Only the owner can accept the agreement for this business.")
    name = " ".join(body.name.split())[:80]
    if not body.accept or len(name) < 3:
        raise HTTPException(400, "Type your full name to accept.")
    st = db.get(Store, u.store_id)
    p = dict(st.profile or {})
    p["agreement"] = {"v": AGREEMENT_VERSION, "at": now(), "name": name, "by": u.id, "ip": client_ip(request)[:48]}
    st.profile = p
    from .models import Audit
    db.add(Audit(who="partner:" + u.id, what=f"partner.agreement {st.id}", detail=f"{AGREEMENT_VERSION} · {name}"))
    return {"ok": True, "version": AGREEMENT_VERSION, "at": p["agreement"]["at"], "by": name}


@r.post("/my-certificate")
async def my_certificate(request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Doctors and pharmacists upload their council registration certificate (PDF or photo) and its valid-until
    date. Any change sends it back for two-admin approval."""
    import re as _r
    import secrets as _s
    from fastapi import UploadFile
    if u.role not in ("doctor", "pharmacist", "owner"):
        raise HTTPException(403, "Only doctors and pharmacists upload a registration certificate.")
    form = await request.form()
    f, exp = form.get("file"), str(form.get("expiry") or "").strip()
    if not _r.fullmatch(r"20\d\d-\d\d-\d\d", exp):
        raise HTTPException(400, "Add the date your registration is valid until.")
    if not hasattr(f, "read"):
        raise HTTPException(400, "Choose the certificate (PDF or photo).")
    data = await f.read()
    mime = (getattr(f, "content_type", "") or "").lower()
    if len(data) > 8_000_000:
        raise HTTPException(413, "That file is over 8 MB.")
    if not (data[:5] == b"%PDF-" or data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"):
        raise HTTPException(400, "Upload a PDF, JPG or PNG.")
    mime = "application/pdf" if data[:5] == b"%PDF-" else "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
    ed = storage.edit_signals(data, mime)               # shown to the two admins who approve it
    data = storage.safe_document(data, mime)            # no scripts in the PDF, no GPS in the photo
    if mime != "application/pdf":
        mime = "image/jpeg"
    storage.virus_scan(data)
    fid = "reg_" + u.id + "_" + _s.token_hex(4)
    storage.put(db, "pcred_" + u.store_id, fid, data, mime, ("registration · possibly edited: " + "; ".join(ed))[:120] if ed else "registration", "partner:" + u.id)
    u.reg_doc, u.reg_expiry, u.verified, u.verify_by = fid, exp, False, ""
    from .models import VerifyDecision
    db.add(VerifyDecision(subject=f"user:{u.id}", name=u.name or u.phone, decision="resubmitted", reason="New certificate uploaded", by="partner:" + u.id))
    return {"ok": True, "regExpiry": exp, "verified": False}


# ---- orders and bookings ---------------------------------------------------------------------------------------------
def rx_age_days(d: str) -> int | None:
    """How old the prescription was, in days, from the date written on it. None when it was not recorded."""
    from datetime import date

    try:
        y, m, dd = (int(x) for x in (d or "").split("-"))
        return max(0, (date.today() - date(y, m, dd)).days)
    except Exception:
        return None


def rx_edit_signals(db: Session, o: Order) -> list[str]:
    """Editing signs found when the family uploaded the prescription(s) on this order (see storage.edit_signals)."""
    from .models import HealthRecord
    from .family import decrypt
    out: list[str] = []
    for fid in (o.rx_files or [])[:6]:
        for x in db.scalars(select(HealthRecord).where(HealthRecord.file_id == fid)).all():
            try:
                out += decrypt(x.blob).get("edited") or []
            except Exception:
                pass
    return list(dict.fromkeys(out))


def _order(db: Session, u: PartnerUser, oid: str, lock: bool = False) -> Order:
    o = db.get(Order, oid, with_for_update=True, populate_existing=True) if lock else db.get(Order, oid)
    if not o or o.store_id != u.store_id:
        raise HTTPException(404, "order not found")
    return o


def porder(db: Session, o: Order) -> dict:
    j = order_json(o)
    h = db.get(Household, o.household_id)
    j["family"] = {"name": h.name if h else "", "city": h.city if h else ""}
    j["memberId"] = o.member_id or ""
    j["householdId"] = o.household_id
    j["rxFiles"] = [f for f in (o.rx_files or []) if db.get(StoredFile, (o.household_id, f)) or (o.member_id and db.get(StoredFile, (o.member_id, f)))] if o.rx_shared else []
    from .carelink import erx_json
    j["erx"] = erx_json(db, o) if o.rx_shared else None
    # "assigned" is deliberately not a plain status button: it needs a person, so the console gets its own
    # Assign control instead and posts to /assign.
    j["next"] = [k for k in (NEXT_LAB if o.kind == "lab" else NEXT_MED).get(j["status"], []) if k != "assigned"]
    j["labels"] = {k: ACTION.get(k, LABEL.get(k, k)) for k in j["next"]}
    j["canAssign"] = o.kind == "lab" and j["status"] in ("confirmed", "assigned")
    if o.kind == "medicine":
        rx = [i for i in (o.items or []) if i.get("rx")]
        v = db.get(PartnerUser, o.verified_by) if o.verified_by else None
        j["rxItems"] = [i.get("name") for i in rx]
        j["needsVerify"] = bool(rx) and not o.verified_at
        j["rxEdited"] = rx_edit_signals(db, o) if rx and o.rx_shared else []
        j["verified"] = {"by": v.name or v.email if v else "", "regNo": v.reg_no if v else "",
                         "at": o.verified_at, "doctor": o.rx_doctor, "doctorReg": o.rx_reg_no,
                         "rxDate": o.rx_date, "rxAgeDays": rx_age_days(o.rx_date),
                         "note": o.verify_note} if o.verified_at else None
        from .models import CatalogMed as _CM
        skus = [i.get("sku") for i in (o.items or []) if i.get("sku")]
        sch = {c.sku: c.schedule for c in db.scalars(select(_CM).where(_CM.sku.in_(skus))).all()} if skus else {}
        j["h1Items"] = [i.get("name") for i in (o.items or []) if sch.get(i.get("sku")) == "H1"]
        prev = set()
        for po in db.scalars(select(Order).where(Order.store_id == o.store_id, Order.household_id == o.household_id, Order.kind == "medicine",
                                                Order.id != o.id, Order.status == "delivered").limit(60)).all():
            prev |= {i.get("sku") for i in (po.items or [])}
        j["newFor"] = [i.get("name") for i in (o.items or []) if prev and i.get("sku") not in prev]
        j["checks"] = next((t.get("checks") for t in reversed(o.timeline or []) if t.get("checks")), None)
    j["hasReport"] = bool(db.get(StoredFile, (o.household_id, f"labrep_{o.id}")))
    from .host import left as _left, window as _window
    j["offerLeft"], j["offerWindow"] = _left(o), _window(o.kind)
    j["courier"], j["pack"] = o.courier or "", o.pack or None
    from .booking import partner_view
    partner_view(o, j)
    if o.kind == "lab":
        a = db.get(PartnerUser, o.agent_id) if o.agent_id else None
        j["agent"] = {"id": a.id, "name": a.name or a.email, "phone": a.phone} if a else None
        tl = o.timeline or []
        at = lambda k: next((x.get("t") for x in reversed(tl) if x.get("s") == k), None)   # noqa: E731
        # When each lane was entered, for the board: collected, report sent, run again
        j["collectedAt"], j["reportAt"], j["rerunAt"] = at("collected"), at("report_uploaded"), at("rerun")
        j["fasting"] = any(("fast" in str(i.get("prep", "")).lower()) or i.get("code") in ("fbs", "lipid", "glucose_f", "fasting", "glu_f") for i in (o.items or []))
    return j


@r.get("/orders")
def orders(status: str = "open", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    q = select(Order).where(Order.store_id == u.store_id)
    closed = ("delivered", "ready", "cancelled", "refunded", "returned")
    if status == "open":
        q = q.where(Order.status.notin_(closed))
    elif status == "closed":
        q = q.where(Order.status.in_(closed))
    rows = db.scalars(q.order_by(Order.created.desc()).limit(200)).all()
    return {"orders": [porder(db, o) for o in rows]}


class StatusIn(BaseModel):
    status: str
    note: str = ""
    code: str = ""
    sample: str = ""


@r.post("/orders/{oid}/status")
def set_status(oid: str, body: StatusIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    # locked: a shop accepting in the last second of its ring and host.tick moving the order on must not interleave
    o = _order(db, u, oid, lock=True)
    cur = order_json(o)["status"]
    allowed = (NEXT_LAB if o.kind == "lab" else NEXT_MED).get(cur, [])
    if body.status == "assigned":
        # Moving a booking to "assigned" without naming anybody is how the family's status line came to say
        # "Phlebotomist assigned" when no phlebotomist had been. Assignment happens one way: through the picker.
        raise HTTPException(400, "Choose the technician who is going — use Assign on the booking.")
    if body.status not in allowed:
        raise HTTPException(400, f"From '{LABEL.get(cur, cur)}' you can go to: {', '.join(LABEL.get(a, a) for a in allowed) or 'nothing'}.")
    if u.role == "delivery" and body.status not in ("out", "delivered"):
        raise HTTPException(403, "Delivery can mark an order out for delivery or delivered. Ask the pharmacist for the rest.")
    if u.role == "tech":
        # a technician works the visit they were sent on; confirming, cancelling and reports stay with the lab
        if o.agent_id != u.id:
            raise HTTPException(403, "This visit is assigned to someone else.")
        if body.status not in ("en_route", "arrived", "collected"):
            raise HTTPException(403, "Ask the lab to do this; technicians update the visit itself.")
    if body.status == "ready" and not db.get(StoredFile, (o.household_id, f"labrep_{o.id}")):
        raise HTTPException(400, "Upload the report first; 'Report ready' sends it to the family.")
    if body.status == "packing" and o.kind == "medicine" and not o.verified_at and any(i.get("rx") for i in (o.items or [])):
        # The family's status line has said "Pharmacist checking" since the first version of this. Until a
        # registered pharmacist has actually signed the prescription off, it is a sentence we are making up.
        raise HTTPException(400, "A registered pharmacist must check the prescription before this is packed.")
    if body.status == "out" and o.kind == "medicine" and o.courier == "uh" and (o.pack or {}).get("handover"):
        if "".join(ch for ch in body.code if ch.isdigit()) != o.pack["handover"]:
            raise HTTPException(400, "That code doesn't match. Ask the rider to read the handover code from their app again.")
    if body.status in ("collected", "delivered"):
        from .booking import check_door
        check_door(o, body.code, body.sample)
    if body.status in ("checking", "confirmed") and not o.accepted_at:
        o.accepted_at = now()
        from .host import close as _close
        _close(db, o, "accepted")
    if body.status == "out" and o.kind == "medicine":
        o.started_at = o.started_at or now()
    if body.status == "delivered":
        o.done_at = now()
    o.status = body.status
    if body.status == "cancelled":
        from .desk import order_return
        order_return(db, o)
    from .activity import act
    act(db, u, "order", f"App order {o.id} · {o.member or 'patient'} · {LABEL.get(body.status, body.status)}", o.id, o.total)
    o.timeline = (o.timeline or []) + [{"s": body.status, "t": now(), "by": u.email, "note": body.note[:200]}]
    s = my_store(db, u)
    title = f"{s.name}: {LABEL.get(body.status, body.status)}"
    from .dispatch import family_line
    fl = family_line(o, s)
    if fl:
        title, ftxt = fl
    bodytxt = ftxt if fl else {"out": "Your medicines are on the way.", "delivered": "Delivered. Rate the pharmacy in Orders.", "collected": "Sample collected; the report follows.",
               "ready": "Your report is in Lab results. Tap Analyse to read it in plain words.", "cancelled": body.note or "The partner cancelled this order.",
               "refunded": "Refund initiated; 5-7 working days.", "returned": "Return received."}.get(body.status, body.note or f"Order THT-{o.id}")
    notify(db, o.household_id, "order", title, bodytxt, {"order": o.id, "status": body.status, "kind": o.kind, "store": s.name}, o.member_id or "", "/app")
    return porder(db, o)


class AssignIn(BaseModel):
    agent: str


# ---- the collection team ---------------------------------------------------------------------------------------------
# A lab with a dozen phlebotomists and ordinary turnover cannot wait on our admin desk for every hire, and it is
# the lab — not us — that employs them, pays them and answers for them at a family's door. So the lab owner runs
# their own roster: we gate the store, the store gates its staff. Doctors stay with admin, because a medical
# council registration is ours to verify and nobody else's.
LIVE_JOB = ("assigned", "en_route", "arrived")


def _owner(u: PartnerUser = Depends(me)) -> PartnerUser:
    if u.role != "owner":
        raise HTTPException(403, "Only the store owner manages the team.")
    return u


def tech_json(db: Session, t: PartnerUser) -> dict:
    jobs = db.scalars(select(Order).where(Order.agent_id == t.id, Order.status.in_(LIVE_JOB))).all()
    on = next((o for o in jobs if o.status in ("en_route", "arrived")), None)
    # A technician added without an address of their own is keyed by a reserved .invalid one (RFC 2606, so it
    # can never reach anybody). It is an internal key, not an address, and is never shown or written to.
    real = "" if t.email.endswith(".invalid") else t.email
    return {"id": t.id, "name": t.name or real or t.phone, "email": real, "phone": t.phone, "active": t.active,
            "openJobs": len(jobs), "lastLogin": t.last_login, "mustChange": t.must_change,
            "rating": t.rating or 0, "ratingN": t.rating_n or 0, "perVisit": getattr(t, "fee", 0) or 0,
            # What the owner needs to know before handing somebody another job: are they out on one already?
            "live": on.status if on else "", "liveOrder": on.id if on else ""}


# Roles a store may create for itself, and what each one needs before it can be created. A pharmacist's
# registration number is not paperwork: dispensing a prescription without a registered pharmacist is the
# offence, and the number is what makes a named person answerable for it. A technician needs a phone because
# the family is given it. Doctors are absent on purpose — a medical council registration is ours to verify.
SELF_ROLES = {
    "tech": {"kinds": ("lab",), "label": "technician", "reg": False, "team": "Collection team"},
    "pharmacist": {"kinds": ("pharmacy",), "label": "pharmacist", "reg": True, "team": "Pharmacists"},
    "staff": {"kinds": ("pharmacy", "lab", "hospital"), "label": "staff member", "reg": False, "team": "Counter and desk"},
    "delivery": {"kinds": ("pharmacy",), "label": "delivery person", "reg": False, "team": "Delivery"},
}


def _role_spec(role: str) -> dict:
    spec = SELF_ROLES.get(role)
    if not spec:
        raise HTTPException(404, "unknown role")
    return spec


@r.get("/techs")
def techs(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """The collection team, for the assign picker and the roster screen."""
    rows = db.scalars(select(PartnerUser).where(PartnerUser.store_id == u.store_id,
                                                PartnerUser.role == "tech").order_by(PartnerUser.name)).all()
    return {"techs": [tech_json(db, t) for t in rows]}


class PayIn(BaseModel):
    perVisit: int = 0


@r.post("/techs/{uid}/pay")
def tech_pay(uid: str, body: PayIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_owner)):
    """What the lab pays this technician per home visit, so their app can show what they earned today. The lab
    pays them; Urban Health only shows the sum."""
    t = db.get(PartnerUser, uid)
    if not t or t.store_id != u.store_id or t.role != "tech":
        raise HTTPException(404)
    if not 0 <= body.perVisit <= 5000:
        raise HTTPException(400, "Per visit: ₹0 to ₹5,000")
    t.fee = body.perVisit
    return tech_json(db, t)


@r.get("/pharmacists")
def pharmacists(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Who at this pharmacy may sign off a prescription."""
    rows = db.scalars(select(PartnerUser).where(PartnerUser.store_id == u.store_id,
                                                PartnerUser.role == "pharmacist").order_by(PartnerUser.name)).all()
    return {"pharmacists": [staff_json(db, t) for t in rows]}


def staff_json(db: Session, t: PartnerUser) -> dict:
    real = "" if t.email.endswith(".invalid") else t.email
    return {"id": t.id, "name": t.name or real or t.phone, "email": real, "phone": t.phone, "role": t.role,
            "regNo": t.reg_no or "", "active": t.active, "lastLogin": t.last_login, "mustChange": t.must_change}


class TechIn(BaseModel):
    name: str
    phone: str
    email: str = ""
    regNo: str = ""
    role: str = "tech"


@r.post("/techs")
def tech_add(body: TechIn, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_owner)):
    """Add somebody to the collection team and hand them a one-time password.

    Name and phone are both required and neither is decoration: the family is told who to expect and is given
    that number to call, which is the whole difference between a home visit and a stranger at the door."""
    import secrets

    s = my_store(db, u)
    spec = _role_spec(body.role)
    if s.kind not in spec["kinds"]:
        raise HTTPException(400, f"A {spec['label']} belongs to a {' or '.join(spec['kinds'])}.")
    name, digits = body.name.strip(), phone10(body.phone)
    if len(name) < 2:
        raise HTTPException(400, f"Enter the {spec['label']}'s full name.")
    if len(digits) != 10 or digits[0] not in "6789":
        raise HTTPException(400, "Enter a 10-digit Indian mobile number.")
    reg = body.regNo.strip().upper()[:40]
    if spec["reg"] and len(reg) < 4:
        # Not paperwork. Dispensing a prescription without a registered pharmacist is the offence, and this
        # number is what puts a named, registered person behind every order that goes out.
        raise HTTPException(400, "A pharmacist needs their State Pharmacy Council registration number.")
    # The phone is a sign-in identifier, so it has to point at one person.
    clash = [x for x in db.scalars(select(PartnerUser).where(PartnerUser.active == True,  # noqa: E712
                                                             PartnerUser.phone_ix == phone_key(digits)).limit(20)).all()
             if phone10(x.phone) == digits]
    if clash:
        raise HTTPException(400, "That mobile number already signs in here.")
    email = body.email.strip().lower()
    if email:
        if "@" not in email:
            raise HTTPException(400, "That email address does not look right.")
        if db.scalar(select(PartnerUser.id).where(PartnerUser.email_ix == email_key(email))):
            raise HTTPException(400, "That email already signs in here.")
    else:
        # No address of their own: the account is still keyed by one, because that column is the primary
        # sign-in everywhere else in the portal. They never type it — they sign in with their phone.
        email = f"{digits}@{body.role}.invalid"
    from .partners2 import INVITE_H, _h, _send_invite
    tok = secrets.token_urlsafe(24)
    t = PartnerUser(store_id=u.store_id, email=email, name=name[:80], phone=digits, role=body.role,
                    reg_no=reg, pw_hash="", must_change=False, active=True, invite_hash=_h(tok), invite_exp=now() + INVITE_H * 3600)
    db.add(t)
    db.flush()
    # A one-time set-up link by SMS (and email if they have one). They choose their own password and set up their
    # authenticator app; nobody else ever sees a password.
    sent = _send_invite(request, t, s, tok)
    out = tech_json(db, t) if body.role == "tech" else staff_json(db, t)
    from .activity import act
    act(db, u, "team", f"Invited {name} as {spec['label']}", t.id)
    out["sentTo"] = sent
    out["signIn"] = digits
    from . import messaging
    if messaging.demo():
        out["demoLink"] = f"/partner/join/{tok}"
    return out


@r.post("/techs/{uid}/reset")
def tech_reset(uid: str, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_owner)):
    """A forgotten password on a doorstep is a job that does not happen. The owner can fix it in a tap."""
    import secrets

    t = db.get(PartnerUser, uid)
    if not t or t.store_id != u.store_id or t.role not in SELF_ROLES:
        raise HTTPException(404, "Not one of your team.")
    from .partners2 import INVITE_H, _h, _send_invite
    tok = secrets.token_urlsafe(24)
    t.pw_hash, t.must_change, t.active = "", False, True
    t.invite_hash, t.invite_exp, t.session_epoch = _h(tok), now() + INVITE_H * 3600, (t.session_epoch or 0) + 1
    sent = _send_invite(request, t, db.get(Store, t.store_id), tok)
    from . import messaging
    return {"id": t.id, "name": t.name, "sentTo": sent, "signIn": t.phone, **({"demoLink": f"/partner/join/{tok}"} if messaging.demo() else {})}


class TechOff(BaseModel):
    active: bool


@r.post("/techs/{uid}/active")
def tech_active(uid: str, body: TechOff, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_owner)):
    """Someone leaves, or is off sick. Turning them off stops them signing in; it does not touch work already
    in their hands, because a half-collected job still needs finishing."""
    t = db.get(PartnerUser, uid)
    if not t or t.store_id != u.store_id or t.role not in SELF_ROLES:
        raise HTTPException(404, "Not one of your team.")
    if not body.active:
        live = db.scalars(select(Order).where(Order.agent_id == t.id, Order.status.in_(("en_route", "arrived")))).all()
        if live:
            raise HTTPException(400, f"They are out on a collection right now (THT-{live[0].id}). Reassign it first.")
    t.active = bool(body.active)
    from .activity import act
    act(db, u, "team", f"{'Turned on' if t.active else 'Turned off'} {t.name or t.phone}'s sign-in", t.id)
    return tech_json(db, t) if t.role == "tech" else staff_json(db, t)


@r.post("/orders/{oid}/assign")
def assign(oid: str, body: AssignIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Name the person who is going. The family is told who to expect, which is most of what a home visit
    needs — a stranger at the door with no name is the complaint every home-collection service gets."""
    o = _order(db, u, oid)
    if o.kind != "lab":
        raise HTTPException(400, "Only lab bookings have a technician.")
    t = db.get(PartnerUser, body.agent)
    if not t or t.store_id != u.store_id or t.role != "tech":
        raise HTTPException(404, "Not one of your technicians.")
    if not t.active:
        raise HTTPException(400, "That technician is not active.")
    if o.status not in ("confirmed", "assigned"):
        raise HTTPException(400, "Confirm the booking first.")
    o.agent_id = t.id
    if o.status != "assigned":
        o.status = "assigned"
    o.timeline = (o.timeline or []) + [{"s": "assigned", "t": now(), "by": u.email, "note": t.name or ""}]
    s = my_store(db, u)
    notify(db, o.household_id, "order", f"{s.name}: {t.name or 'Your technician'} is assigned",
           f"{t.name or 'A technician'} will collect your sample. You can call them from the app.",
           {"order": o.id, "status": "assigned", "kind": "lab", "agent": t.name or ""}, o.member_id or "", "/app")
    return porder(db, o)


# ---- dispensing a prescription ---------------------------------------------------------------------------------------
def _pharmacist(u: PartnerUser = Depends(me)) -> PartnerUser:
    """Who may sign a prescription off. An owner who is themselves the registered pharmacist qualifies; a
    counter assistant does not, which is the entire point of the registration number."""
    if u.role not in ("pharmacist", "owner"):
        raise HTTPException(403, "Only a registered pharmacist can check a prescription.")
    if not (u.reg_no or "").strip():
        raise HTTPException(403, "Add your State Pharmacy Council registration number before checking prescriptions.")
    if u.must_change:
        raise HTTPException(403, "Choose your own password first.")
    if not u.verified:
        raise HTTPException(403, "Urban Health is still checking your registration certificate. Upload it under Profile if you haven't; prescriptions open once two of our team have approved it.")
    return u


# Doorstep delivery under MoHFW s.26B (26 March 2020) asks for a prescription no older than 30 days for a
# repeat of a chronic medicine and 7 days for an acute course. It is a flag here, never a block: the
# registered pharmacist is the professional, and software substituting its judgement for theirs is exactly
# what the Telemedicine Practice Guidelines forbid. We state the fact; they decide.
RX_AGE = {"chronicDays": 30, "acuteDays": 7,
          "note": "Doorstep delivery asks for a prescription no older than 30 days for a repeat, 7 for an acute course. "
                  "You are the registered pharmacist — this is a note, not a refusal."}


@r.get("/rx-rules")
def rx_rules(u: PartnerUser = Depends(me)):
    return RX_AGE


class VerifyIn(BaseModel):
    doctor: str = ""          # prescriber's name, as written on the prescription
    regNo: str = ""           # their medical council registration
    rxDate: str = ""          # the date on the prescription
    note: str = ""
    checks: dict = {}         # what the pharmacist confirmed: {"signature": bool, "clash": bool, "h1": bool}


@r.post("/orders/{oid}/verify")
def verify_rx(oid: str, body: VerifyIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_pharmacist)):
    """A named, registered pharmacist signs this prescription off.

    What is recorded is who checked it, when, and the three things about the prescription that make it
    checkable afterwards: the prescriber, their registration number, and its date. Nothing about the order's
    contents is editable here, because Rule 65(11-A) forbids substitution outright — if a prescribed medicine
    cannot be supplied, the order is refused or part-supplied, never quietly swapped."""
    o = _order(db, u, oid)
    if o.kind != "medicine":
        raise HTTPException(400, "Only medicine orders carry a prescription.")
    if not any(i.get("rx") for i in (o.items or [])):
        raise HTTPException(400, "Nothing on this order needs a prescription.")
    if not o.rx_shared or not (o.rx_files or []):
        raise HTTPException(400, "The family has not shared a prescription yet. Message them to ask for it.")
    if o.verified_at:
        raise HTTPException(409, "This prescription has already been checked.")
    doctor, reg = body.doctor.strip()[:120], body.regNo.strip().upper()[:40]
    if len(doctor) < 3:
        raise HTTPException(400, "Enter the prescriber's name as written on the prescription.")
    if len(reg) < 4:
        raise HTTPException(400, "Enter the prescriber's registration number from the prescription.")
    if not any(ch.isdigit() for ch in reg):
        raise HTTPException(400, "A medical council registration number has digits in it. Check it on the prescription.")
    from datetime import date as _date
    try:
        rxd = _date.fromisoformat(body.rxDate.strip()[:10])
    except ValueError:
        raise HTTPException(400, "Enter the date written on the prescription.")
    if rxd > _date.today():
        raise HTTPException(400, "The prescription date is in the future. Check it with the family before dispensing.")
    edited = rx_edit_signals(db, o)
    if edited and len(body.note.strip()) < 15:
        raise HTTPException(400, "This prescription shows signs of editing (" + "; ".join(edited).lower() + "). Write how you confirmed it is genuine, "
                                 "for example that you called the doctor, or refuse the order.")
    o.verified_by, o.verified_at = u.id, now()
    o.rx_doctor, o.rx_reg_no, o.rx_date, o.verify_note = doctor, reg, rxd.isoformat(), body.note.strip()[:400]
    checks = {k: bool(body.checks.get(k)) for k in ("signature", "clash", "h1") if k in body.checks}
    o.timeline = (o.timeline or []) + [{"s": "checking", "t": now(), "by": u.email, "checks": checks or None,
                                        "note": f"Checked by {u.name or u.email} (Reg {u.reg_no})"}]
    from .activity import act
    act(db, u, "order", f"Prescription checked on order {o.id} · Dr {doctor} · Reg {reg}", o.id)
    s = my_store(db, u)
    notify(db, o.household_id, "order", f"{s.name}: prescription checked",
           f"{u.name or 'Our pharmacist'} has checked your prescription. Your order is being packed.",
           {"order": o.id, "status": "checking", "kind": "medicine"}, o.member_id or "", "/app")
    return porder(db, o)


class RefuseIn(BaseModel):
    reason: str


@r.post("/orders/{oid}/refuse")
def refuse_rx(oid: str, body: RefuseIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_pharmacist)):
    """The pharmacist will not dispense this. The family is told plainly why, because "cancelled" with no
    reason sends them to another pharmacy to try the same prescription again."""
    o = _order(db, u, oid)
    if o.kind != "medicine":
        raise HTTPException(400, "Only medicine orders carry a prescription.")
    if o.status in ("out", "delivered", "cancelled"):
        raise HTTPException(400, "Too late to refuse this one.")
    reason = body.reason.strip()[:300]
    if len(reason) < 5:
        raise HTTPException(400, "Tell the family why — they will otherwise take the same prescription elsewhere.")
    o.status = "cancelled"
    o.timeline = (o.timeline or []) + [{"s": "cancelled", "t": now(), "by": u.email, "reason": reason,
                                        "note": f"Refused by {u.name or u.email} (Reg {u.reg_no})"}]
    s = my_store(db, u)
    notify(db, o.household_id, "order", f"{s.name}: prescription not dispensed", reason,
           {"order": o.id, "status": "cancelled", "kind": "medicine"}, o.member_id or "", "/app")
    return porder(db, o)


# ---- picking several orders at once ----------------------------------------------------------------------------------
# The list is what still needs picking, so an order leaves it the moment it is packed. Including "packing"
# here would leave every finished batch on the screen, and a list that does not shrink as you work it is one
# nobody trusts by the third batch of the morning.
PICKABLE = ("checking",)


@r.get("/picklist")
def picklist(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Everything waiting to be packed, gathered by medicine rather than by order.

    A pharmacist with fifteen orders open does not walk the shelves fifteen times. They want to know that
    eighty-five strips of Amoxicillin come off one shelf, and which orders those eighty-five are for. So the
    lines come back aggregated, each carrying the orders that make it up.

    Orders whose prescription has not been checked are still listed, and said to be waiting, rather than
    quietly left out: a picker who cannot see why an order is missing will assume the list is wrong."""
    s = my_store(db, u)
    if s.kind != "pharmacy":
        raise HTTPException(400, "Pick lists are for pharmacies.")
    rows = db.scalars(select(Order).where(Order.store_id == s.id, Order.kind == "medicine",
                                          Order.status.in_(PICKABLE)).order_by(Order.created)).all()
    lines: dict[str, dict] = {}
    orders = []
    for o in rows:
        rx = [i for i in (o.items or []) if i.get("rx")]
        waiting = bool(rx) and not o.verified_at
        orders.append({"id": o.id, "member": o.member or "", "status": o.status, "created": o.created,
                       "items": len(o.items or []), "total": o.total, "waiting": waiting,
                       "ready": not waiting})
        for i in (o.items or []):
            key = i.get("sku") or i.get("name") or "?"
            ln = lines.setdefault(key, {"sku": i.get("sku", ""), "name": i.get("name") or key,
                                        "rx": bool(i.get("rx")), "qty": 0, "orders": [], "waiting": 0})
            q = int(i.get("qty") or 1)
            ln["qty"] += q
            ln["orders"].append({"id": o.id, "member": o.member or "", "qty": q, "waiting": waiting})
            if waiting:
                ln["waiting"] += q
    out = sorted(lines.values(), key=lambda x: (not x["rx"], -x["qty"], x["name"]))
    return {"lines": out, "orders": orders,
            "ready": sum(1 for o in orders if o["ready"]), "waiting": sum(1 for o in orders if o["waiting"])}


class BatchIn(BaseModel):
    orders: list[str]


@r.post("/batch/pack")
def batch_pack(body: BatchIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Mark a picked batch packed, in one action.

    Each order is still put through the same single-order rules, and one that fails them does not stop the
    others — it comes back named, with the reason. A batch action that rolls everything back because one
    prescription is unchecked means the pharmacist does the whole batch again by hand."""
    from .routes import order_json

    s = my_store(db, u)
    done, skipped = [], []
    for oid in body.orders[:100]:
        o = db.get(Order, oid)
        if not o or o.store_id != s.id or o.kind != "medicine":
            skipped.append({"id": oid, "why": "not one of your orders"})
            continue
        cur = order_json(o)["status"]
        if cur == "packing":
            done.append(o.id)                      # already there; a second tap is a tap
            continue
        if cur != "checking":
            skipped.append({"id": o.id, "why": f"it is at '{LABEL.get(cur, cur)}', not checking"})
            continue
        if any(i.get("rx") for i in (o.items or [])) and not o.verified_at:
            skipped.append({"id": o.id, "why": "the prescription has not been checked"})
            continue
        o.status = "packing"
        o.timeline = (o.timeline or []) + [{"s": "packing", "t": now(), "by": u.email, "note": "picked in a batch"}]
        notify(db, o.household_id, "order", f"{s.name}: {LABEL.get('packing', 'Packing')}",
               "Your medicines are being packed.", {"order": o.id, "status": "packing", "kind": "medicine",
                                                    "store": s.name}, o.member_id or "", "/app")
        done.append(o.id)
    return {"packed": done, "skipped": skipped}


# ---- what the partner earned -----------------------------------------------------------------------------------------
@r.get("/earnings")
def earnings(months: int = 6, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(_owner)):
    """The store's own statement, month by month.

    A partner who cannot see what they earned will telephone to ask, every week, and will be right to. The
    figures here are the same computation the admin side settles against — not a second, friendlier one.

    Direction is spelled out rather than netted into a single number, because the two are different events: we
    transfer them what we hold, and they transfer us the fee on the cash they took at the door."""
    from datetime import datetime

    from .network import IST, fee_for, settlement_rows

    s = my_store(db, u)
    months = max(1, min(int(months or 6), 24))
    nowdt = datetime.now(IST)
    out = []
    y, m = nowdt.year, nowdt.month
    for _ in range(months):
        key = f"{y:04d}-{m:02d}"
        row = next((x for x in settlement_rows(db, key) if x["storeId"] == s.id), None)
        out.append({"month": key, "orders": row["orders"] if row else 0, "gross": row["gross"] if row else 0,
                    "lab": row["lab"] if row else 0, "medicine": row["medicine"] if row else 0,
                    "cash": row["cod"] if row else 0, "online": row["online"] if row else 0,
                    "refunds": row["refunds"] if row else 0,
                    "feePct": row["feePct"] if row else fee_for(s), "fee": row["fee"] if row else 0,
                    "weOweYou": row["payableToPartner"] if row else 0,
                    "youOweUs": row["dueFromPartner"] if row else 0,
                    "settled": bool(row and row["settled"]), "settledAt": row["settledAt"] if row else None,
                    "settledRef": row["settledRef"] if row else ""})
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return {"store": s.name, "commissionPct": fee_for(s), "months": out}


@r.get("/orders/{oid}/rx/{file_id}")
def read_rx(oid: str, file_id: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """The prescription the family chose to share with this order; nothing else in their vault is reachable."""
    o = _order(db, u, oid)
    if not o.rx_shared or file_id not in (o.rx_files or []):
        raise HTTPException(404, "not shared")
    got = storage.get(db, o.household_id, file_id) or (storage.get(db, o.member_id, file_id) if o.member_id else None)   # per-person files live under the person
    if not got:
        raise HTTPException(404, "not synced yet")
    row, data = got
    return RawResponse(data, media_type=row.mime, headers={"Cache-Control": "private, no-store", "Content-Disposition": f'inline; filename="{row.name or file_id}"'})


@r.put("/orders/{oid}/report")
async def upload_report(oid: str, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """The lab's PDF goes straight into the family's encrypted document store under this booking."""
    o = _order(db, u, oid)
    if o.kind != "lab":
        raise HTTPException(400, "Reports belong to lab bookings.")
    data = await request.body()
    mime = (request.headers.get("content-type") or "").split(";")[0].strip()
    if not data or len(data) > storage.MAX_FILE:
        raise HTTPException(413, "PDF up to 15 MB")
    if mime not in ("application/pdf", "image/jpeg", "image/png"):
        raise HTTPException(415, "PDF or image only")
    s = my_store(db, u)
    name = request.headers.get("x-file-name", "")[:120] or f"{s.name} report {time.strftime('%d-%m-%Y')}"
    try:
        mime, name = storage.checked(data, name)
        storage.put(db, o.household_id, f"labrep_{o.id}", data, mime, name, "partner:" + u.id)
        db.flush()
        try:
            from .partners2 import check_report
            check_report(db, o, s, data, mime)
        except Exception as e:                       # a quality check must never stop a family getting their report
            print("[quality] check failed:", type(e).__name__, str(e)[:120], flush=True)
    except Exception as e:
        print("[partner] report store failed:", type(e).__name__, str(e)[:200], flush=True)
        raise HTTPException(502, "The report could not be stored right now; try again in a minute.")
    _to_person_records(db, o, s, data, mime, name, u)
    o.timeline = (o.timeline or []) + [{"s": "report_uploaded", "t": now(), "by": u.email}]
    if order_json(o)["status"] in ("placed", "confirmed", "collected", "processing"):
        o.status = "ready"
        o.timeline = o.timeline + [{"s": "ready", "t": now(), "by": u.email}]
    tests = ", ".join(i.get("name", "") for i in (o.items or [])[:3])
    # v2 (Nov 2026): the notice opens the 3D body, where the new results light up on their organs
    notify(db, o.household_id, "lab_result", f"Your report is ready · {s.name}", f"{tests}. Tap to see it on your body.",
           {"order": o.id, "fileId": f"labrep_{o.id}", "store": s.name, "name": name, "mime": mime, "size": len(data), "tests": [i.get("name", "") for i in (o.items or [])]}, o.member_id or "", "/app/summary#body")
    return porder(db, o)


# ---- board 9: a report is read and checked before it reaches the family
# The reading is done here, on our server, with the rules reader (text PDFs). Nothing goes to an outside AI service:
# the family has not been asked yet, and the lab is only checking its own work.
ORGAN_OF = {"hba1c": "pancreas", "glu_f": "pancreas", "glu_pp": "pancreas", "glu_r": "pancreas", "creat": "kidneys", "urea": "kidneys",
            "egfr": "kidneys", "uric": "kidneys", "na": "kidneys", "k": "kidneys", "alt": "liver", "ast": "liver", "alp": "liver",
            "bili": "liver", "alb": "liver", "tc": "heart", "ldl": "heart", "hdl": "heart", "tg": "heart", "vldl": "heart",
            "tsh": "thyroid", "t3": "thyroid", "t4": "thyroid", "hb": "blood", "wbc": "blood", "plt": "blood", "rbc": "blood",
            "mcv": "blood", "pcv": "blood", "esr": "blood", "crp": "blood", "ferr": "blood", "b12": "blood", "vitd": "bones", "ca": "bones",
            "psa": "prostate"}


def _read_report(data: bytes, mime: str) -> list[dict]:
    from . import ai
    text = ai.readable_text(data, mime)[0] if data else ""     # a phone photo of the report works too
    if not text.strip():
        return []
    out = []
    for f in ai.local_report(text, {}).get("findings", []):
        lo, hi = ai.LAB[f["code"]][2], ai.LAB[f["code"]][3]
        out.append({"code": f["code"], "test": f["test"], "value": f["value"], "unit": f["unit"], "low": lo, "high": hi,
                    "flag": f["flag"], "organ": ORGAN_OF.get(f["code"], "")})
    return out


def _earlier_readings(db: Session, o: Order) -> dict[str, list[dict]]:
    """This person's last results at this lab, read back from the reports the lab itself sent. Nothing extra is stored."""
    q = select(Order).where(Order.store_id == o.store_id, Order.household_id == o.household_id, Order.kind == "lab",
                            Order.id != o.id, Order.created < (o.created or now()))
    if o.member_id:
        q = q.where(Order.member_id == o.member_id)
    hist: dict[str, list[dict]] = {}
    for prev in db.scalars(q.order_by(Order.created.desc()).limit(3)).all():
        try:
            got = storage.get(db, prev.household_id, f"labrep_{prev.id}")
            if not got:
                continue
            row, data = got
            vals = _read_report(data, row.mime)
        except Exception as e:      # an unreadable old report only means less history, never a failed check
            print("[partner] earlier report unreadable:", type(e).__name__, flush=True)
            continue
        for v in vals:
            hist.setdefault(v["code"], []).append({"t": prev.created, "value": v["value"]})
    for k in hist:
        hist[k].sort(key=lambda x: x["t"])
    return hist


def _jumps(values: list[dict], hist: dict) -> list[dict]:
    """A result worth a second look: it moved out of range since last time, or moved by a fifth or more."""
    out = []
    for v in values:
        prev = (hist.get(v["code"]) or [None])[-1]
        if not prev or not prev["value"]:
            continue
        a, b = prev["value"], v["value"]
        was_in = v["low"] <= a <= v["high"]
        big = abs(b - a) / abs(a) >= 0.2 if a else False
        if (was_in and v["flag"] != "normal") or (big and v["flag"] != "normal") or (v["code"] == "hba1c" and abs(b - a) >= 0.5):
            out.append({"code": v["code"], "test": v["test"], "from": a, "to": b, "unit": v["unit"], "since": prev["t"]})
    return out


@r.post("/orders/{oid}/report/read")
async def read_report(oid: str, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Read a report before sending it: the values with their ranges, and anything that moved a lot since this
    person's last test here. Nothing is stored and nothing reaches the family until Sign and send."""
    o = _order(db, u, oid)
    if o.kind != "lab":
        raise HTTPException(400, "Reports belong to lab bookings.")
    if u.role == "tech":
        raise HTTPException(403, "Reports are checked at the lab.")
    data = await request.body()
    mime = (request.headers.get("content-type") or "").split(";")[0].strip()
    if not data or len(data) > storage.MAX_FILE:
        raise HTTPException(413, "PDF up to 15 MB")
    if mime not in ("application/pdf", "image/jpeg", "image/png"):
        raise HTTPException(415, "PDF or image only")
    values = _read_report(data, mime)
    hist = _earlier_readings(db, o)
    jumps = _jumps(values, hist)
    return {"read": bool(values), "values": values, "jumps": jumps,
            "history": {k: v for k, v in hist.items() if any(x["code"] == k for x in values)},
            "why": "" if values else ("Photos and scanned PDFs can't be read here; check the values by eye." if mime != "application/pdf"
                                      else "No values could be read from this PDF; check them by eye.")}


class RerunIn(BaseModel):
    note: str = ""


@r.post("/orders/{oid}/rerun")
def rerun(oid: str, body: RerunIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """The sample is run again before anything is sent. The family's booking stays 'in the lab'."""
    o = _order(db, u, oid)
    if o.kind != "lab" or o.status not in ("collected", "processing"):
        raise HTTPException(409, "Only a sample in the lab can be run again.")
    if u.role == "tech":
        raise HTTPException(403, "Reports are checked at the lab.")
    o.status = "processing"
    o.timeline = (o.timeline or []) + [{"s": "rerun", "t": now(), "by": u.email, "note": body.note.strip()[:200]}]
    return porder(db, o)


def _to_person_records(db: Session, o: Order, s: Store, data: bytes, mime: str, name: str, u: PartnerUser) -> None:
    """The family's app shows reports per person (Lab > My reports). A booking made for a profile puts the lab's
    report there too, unread, so the person sees it where they look and can tap Analyse; before this, it reached
    only the household inbox and the person's Lab tab stayed empty."""
    if not o.member_id:
        return
    try:
        import datetime as _dt
        import hashlib as _hl
        from .family import encrypt
        from .models import HealthRecord, Person, new_id
        p = db.get(Person, o.member_id)
        if not p or p.household_id != o.household_id:
            return
        sha = _hl.sha256(data).hexdigest()
        fid = new_id("f")
        storage.put(db, p.id, fid, data, mime, name, "partner:" + u.id)
        tests = [i.get("name", "") for i in (o.items or [])]
        rec = {"title": (", ".join(tests[:2]) + (f" +{len(tests) - 2}" if len(tests) > 2 else "")) or "Lab report", "doc": "report",
               "lab": s.name, "date": _dt.date.today().isoformat(), "findings": [], "medicines": [], "summary": "", "focus": [],
               "followups": [], "questions": [], "warnings": [], "engine": "", "mime": mime, "name": name[:120], "checked": False,
               "sha": sha, "sig": "", "fromLab": {"order": o.id, "store": s.name}, "patient": {}, "unread": True}
        x = HealthRecord(person_id=p.id, kind="report", blob=encrypt(rec), file_id=fid, day=rec["date"], by_user="")
        db.add(x)
        db.flush()
        from .people import index_record
        index_record(db, x, rec)
    except Exception as e:     # the household copy is already stored; this must never block the report reaching the family
        print("[partner] person record failed:", type(e).__name__, str(e)[:160], flush=True)


# ---- appointments (hospitals / clinics) -----------------------------------------------------------------------------------
@r.get("/appointments")
def appts(status: str = "open", db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    q = select(Appointment).where(Appointment.store_id == u.store_id)
    if status == "open":
        q = q.where(Appointment.status.in_(("requested", "confirmed", "rescheduled")))
    rows = db.scalars(q.order_by(Appointment.created.desc()).limit(200)).all()
    return {"appointments": [appt_json(db, a) for a in rows]}


class ApptAct(BaseModel):
    status: str
    slotDate: str = ""
    slotTime: str = ""
    doctor: str = ""
    note: str = ""


@r.post("/appointments/{aid}")
def appt_set(aid: str, body: ApptAct, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    a = db.get(Appointment, aid)
    if not a or a.store_id != u.store_id:
        raise HTTPException(404)
    if body.status not in ("confirmed", "rescheduled", "declined", "done"):
        raise HTTPException(400, "status must be confirmed, rescheduled, declined or done")
    if body.status in ("confirmed", "rescheduled") and len(body.slotDate) != 10:
        raise HTTPException(400, "Give the confirmed date (and time).")
    a.status, a.updated, a.note = body.status, now(), body.note[:300]
    if body.slotDate:
        a.slot_date, a.slot_time = body.slotDate, body.slotTime[:8]
    if body.doctor:
        a.doctor = body.doctor[:80]
    s = my_store(db, u)
    when = f"{a.slot_date} {a.slot_time}".strip()
    msg = {"confirmed": f"Confirmed for {when}" + (f" with {a.doctor}" if a.doctor else ""), "rescheduled": f"New time offered: {when}. Open Appointments to accept or cancel.",
           "declined": body.note or "No slot available; please call the hospital.", "done": "Thank you for visiting. Add the prescription or report through the assistant."}[body.status]
    wa_say = {"confirmed": f"it is confirmed for {when}", "rescheduled": f"a new time is offered, {when}. Accept or cancel it in the app",
              "declined": "the hospital could not give a slot. Please book another time"}.get(body.status)
    notify(db, a.household_id, "appointment", f"{s.name}: visit {body.status}", msg, {"appointment": a.id, "status": a.status, "store": s.name}, a.member_id, "/app",
           wa=("WA_TEMPLATE_VISIT", [wa_say]) if wa_say else ())
    return appt_json(db, a)


# ---- price list and profile --------------------------------------------------------------------------------------------------
@r.get("/prices")
def prices(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = my_store(db, u)
    if s.kind == "lab":
        have = {t.code: t for t in db.scalars(select(LabTest).where(LabTest.store_id == s.id)).all()}
        return {"kind": "lab", "tests": [{"code": c, "name": v[0], "typical": v[1], "price": have[c].price if c in have else None, "tat": have[c].tat_hours if c in have else v[2], "fasting": v[3]} for c, v in TESTS.items()]}
    have = {i.sku: i for i in db.scalars(select(StoreItem).where(StoreItem.store_id == s.id)).all()}
    return {"kind": s.kind, "items": [{"sku": x["id"], "name": x["name"], "form": x.get("form", ""), "cat": x.get("cat", ""), "mrp": x["mrp"], "rx": bool(x.get("rx")),
                                      "price": have[x["id"]].price if x["id"] in have else None, "stock": have[x["id"]].stock if x["id"] in have else 0} for x in CATALOG]}


class PricesIn(BaseModel):
    tests: list[dict] = []
    items: list[dict] = []


@r.put("/prices")
def set_prices(body: PricesIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = my_store(db, u)
    n = 0
    if s.kind == "lab":
        have = {t.code: t for t in db.scalars(select(LabTest).where(LabTest.store_id == s.id)).all()}
        for t in body.tests:
            code = t.get("code")
            if code not in TESTS:
                continue
            price = t.get("price")
            if price in (None, "", 0):
                if code in have:
                    db.delete(have[code]); n += 1
                continue
            price = max(1, min(100000, int(price)))
            tat = max(1, min(720, int(t.get("tat") or TESTS[code][2])))
            if code in have:
                have[code].price, have[code].tat_hours = price, tat
            else:
                db.add(LabTest(store_id=s.id, code=code, name=TESTS[code][0], price=price, tat_hours=tat, fasting=TESTS[code][3]))
            n += 1
    else:
        cat = {x["id"]: x for x in CATALOG}
        have = {i.sku: i for i in db.scalars(select(StoreItem).where(StoreItem.store_id == s.id)).all()}
        for it in body.items:
            sku = it.get("sku")
            if sku not in cat:
                continue
            price = it.get("price")
            if price in (None, "", 0):
                if sku in have:
                    db.delete(have[sku]); n += 1
                continue
            price = max(1, min(100000, int(price)))
            stock = max(0, min(9999, int(it.get("stock") or 0)))
            if sku in have:
                have[sku].price, have[sku].stock = price, stock
            else:
                db.add(StoreItem(store_id=s.id, sku=sku, name=cat[sku]["name"], mrp=cat[sku]["mrp"], price=price, stock=stock))
            n += 1
    return {"ok": True, "changed": n}


class ProfileIn(BaseModel):
    phone: str = ""
    hours: str = ""
    open24: bool | None = None
    homeCollection: bool | None = None
    collectionFee: int | None = None
    delivery: bool | None = None
    deliveryFee: int | None = None
    freeAbove: int | None = None
    etaMin: int | None = None
    discount: float | None = None
    distributor: str | None = None
    sos: bool | None = None


@r.post("/prices/import")
async def import_prices(request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """CSV from the shop's own software: labs `code,price,tat_hours`; pharmacies `sku,price,mrp,stock`. Unknown codes/skus are reported, not guessed."""
    import csv
    import io
    s = my_store(db, u)
    data = (await request.body()).decode("utf-8", "ignore")
    rows = list(csv.DictReader(io.StringIO(data)))
    if not rows:
        raise HTTPException(400, "Empty CSV. First line must be the header.")
    rows = [{k.strip().lower(): (v or "").strip() for k, v in r.items() if k} for r in rows]
    n, skipped = 0, []
    if s.kind == "lab":
        have = {t.code: t for t in db.scalars(select(LabTest).where(LabTest.store_id == s.id)).all()}
        for r in rows:
            code = r.get("code", "").lower()
            if code not in TESTS:
                skipped.append(code or "?"); continue
            try:
                price = int(float(r.get("price") or 0))
            except ValueError:
                skipped.append(code); continue
            tat = int(float(r.get("tat_hours") or r.get("tat") or TESTS[code][2]))
            if code in have:
                have[code].price, have[code].tat_hours = price, max(1, min(720, tat))
            else:
                db.add(LabTest(store_id=s.id, code=code, name=TESTS[code][0], price=price, tat_hours=max(1, min(720, tat)), fasting=TESTS[code][3]))
            n += 1
    else:
        cat = {c["id"]: c for c in CATALOG}
        have = {i.sku: i for i in db.scalars(select(StoreItem).where(StoreItem.store_id == s.id)).all()}
        for r in rows:
            sku = r.get("sku", "").lower()
            if sku not in cat and sku not in have:
                skipped.append(sku or "?"); continue
            try:
                price = int(float(r.get("price") or 0)); mrp = int(float(r.get("mrp") or 0)) or price; stock = int(float(r.get("stock") or 0))
            except ValueError:
                skipped.append(sku); continue
            if price > mrp:
                skipped.append(sku + " (price > MRP)"); continue
            if sku in have:
                have[sku].price, have[sku].mrp, have[sku].stock = price, mrp, stock
            else:
                db.add(StoreItem(store_id=s.id, sku=sku, name=cat[sku]["name"], price=price, mrp=mrp, stock=stock))
            n += 1
    return {"updated": n, "skipped": skipped[:50], "skippedCount": len(skipped)}


@r.put("/profile")
def set_profile(body: ProfileIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = my_store(db, u)
    if body.phone:
        s.phone = body.phone[:24]
    if body.hours:
        s.hours = body.hours[:80]
    for src, dst, lo, hi in (("collectionFee", "collection_fee", 0, 2000), ("deliveryFee", "delivery_fee", 0, 500), ("freeAbove", "free_above", 0, 100000), ("etaMin", "eta_min", 10, 10080)):
        v = getattr(body, src)
        if v is not None:
            setattr(s, dst, max(lo, min(hi, int(v))))
    for src, dst in (("open24", "open_24h"), ("homeCollection", "home_collection"), ("delivery", "delivery")):
        v = getattr(body, src)
        if v is not None:
            setattr(s, dst, bool(v))
    if body.discount is not None:
        s.discount_pct = max(0, min(50, float(body.discount)))
    if body.distributor is not None:
        d = "".join(ch for ch in body.distributor if ch.isdigit() or ch == "+")[:16]
        s.profile = {**(s.profile or {}), "distributor": d}
    if body.sos is not None:
        s.profile = {**(s.profile or {}), "sos": bool(body.sos)}
    return me_json(db, u)["store"]


# ---- messages with families -------------------------------------------------------------------------------------------------
@r.get("/threads")
def threads(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    rows = db.scalars(select(Message).where(Message.store_id == u.store_id).order_by(Message.t.desc()).limit(600)).all()
    seen, out = {}, []
    for m in rows:
        if m.household_id in seen:
            if m.sender == "family" and not m.read_partner:
                seen[m.household_id]["unread"] += 1
            continue
        h = db.get(Household, m.household_id)
        seen[m.household_id] = {"household": m.household_id, "family": (h.name if h else "Family") or "Family", "city": h.city if h else "", "last": msg_json(m), "unread": 1 if (m.sender == "family" and not m.read_partner) else 0}
        out.append(seen[m.household_id])
    return {"threads": out}


@r.get("/threads/{hid}")
def thread(hid: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    rows = db.scalars(select(Message).where(Message.store_id == u.store_id, Message.household_id == hid).order_by(Message.t.asc()).limit(300)).all()
    if not rows:
        raise HTTPException(404)
    for m in rows:
        if m.sender == "family":
            m.read_partner = True
    return {"messages": [msg_json(m) for m in rows]}


class PMsg(BaseModel):
    text: str


@r.post("/threads/{hid}")
def reply(hid: str, body: PMsg, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = my_store(db, u)
    ok = db.scalar(select(Message.id).where(Message.store_id == s.id, Message.household_id == hid)) or db.scalar(select(Order.id).where(Order.store_id == s.id, Order.household_id == hid)) \
        or db.scalar(select(Appointment.id).where(Appointment.store_id == s.id, Appointment.household_id == hid))
    if not ok:
        raise HTTPException(403, "You can message families who have an order, booking or visit with you.")
    text = body.text.strip()[:2000]
    if not text:
        raise HTTPException(400, "empty")
    m = Message(household_id=hid, store_id=s.id, sender="partner", sender_name=u.name or s.name, text=text, read_partner=True)
    db.add(m)
    db.flush()
    notify(db, hid, "message", f"Message from {s.name}", text[:140], {"store": s.id, "storeName": s.name}, "", "/app")
    return msg_json(m)


@r.get("/thread-file/{hid}/{file_id}")
def thread_file(hid: str, file_id: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """A document the family attached in a message to this store."""
    m = db.scalar(select(Message).where(Message.store_id == u.store_id, Message.household_id == hid, Message.file_id == file_id, Message.sender == "family"))
    if not m:
        raise HTTPException(404)
    got = storage.get(db, hid, file_id)
    if not got:
        raise HTTPException(404, "not synced yet")
    row, data = got
    return RawResponse(data, media_type=row.mime, headers={"Cache-Control": "private, no-store"})


# ---- the incoming-order flow: pass, pack with proof, ask for a rider -------------------------------------------------
class PassIn(BaseModel):
    reason: str = "busy"            # busy | no_stock | closed | far


@r.post("/orders/{oid}/pass")
def pass_order(oid: str, body: PassIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Can't take it: it goes to the next nearest pharmacy at once instead of waiting out the three minutes."""
    o = _order(db, u, oid, lock=True)
    if o.kind not in ("medicine", "lab") or o.status != "placed" or o.accepted_at:
        raise HTTPException(409, "Only a new order can be passed on.")
    from .host import close as _close, move_on
    _close(db, o, "declined", body.reason[:40])
    o.timeline = (o.timeline or []) + [{"s": "passed", "t": now(), "by": u.email, "note": body.reason[:40]}]
    move_on(db, o)
    return {"ok": True}


class PackIn(BaseModel):
    lines: dict = {}               # {index: true} — every line must be ticked
    bill: int = 0                  # the amount on the pharmacy's own bill, in rupees


@r.post("/orders/{oid}/pack")
async def pack_order(oid: str, request: Request, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Packed, with proof: every line ticked, the bill amount, and photos of the bill and the sealed bag."""
    form = await request.form()
    o = _order(db, u, oid)
    if o.kind != "medicine" or order_json(o)["status"] != "checking":
        raise HTTPException(409, "Only an accepted order can be packed.")
    if any(i.get("rx") for i in (o.items or [])) and not o.verified_at:
        raise HTTPException(400, "A registered pharmacist must check the prescription before this is packed.")
    ticks = str(form.get("lines") or "").split(",")
    if len([t for t in ticks if t != ""]) < len(o.items or []):
        raise HTTPException(400, "Tick every medicine as you put it in the bag.")
    try:
        bill = int(float(form.get("bill") or 0))
    except ValueError:
        bill = 0
    if bill <= 0:
        raise HTTPException(400, "Enter the amount on your bill.")
    import secrets as _sec
    hc = f"{_sec.randbelow(9000) + 1000}"
    while hc == (o.door_code or ""):
        hc = f"{_sec.randbelow(9000) + 1000}"
    # The handover code (board "Ready for pickup"): the rider says it at the counter, so a sealed bag only ever leaves
    # with the person who was sent for it. It is not the family's doorstep code.
    pk = {"lines": len(o.items or []), "bill": bill, "by": u.email, "t": now(), "handover": hc}
    for k in ("billPhoto", "bagPhoto"):
        f = form.get(k)
        if f is not None and hasattr(f, "read"):
            data = await f.read()
            if len(data) > 8 * 1024 * 1024:
                raise HTTPException(413, "Photo is over 8 MB.")
            if data:
                fid = f"pack_{o.id}_{k}"
                storage.put(db, o.household_id, fid, data, getattr(f, "content_type", "image/jpeg") or "image/jpeg", f"{k}.jpg", u.email)
                pk[k] = fid
    try:
        import json as _json
        sc = _json.loads(str(form.get("scans") or "{}"))
        if isinstance(sc, dict) and sc:
            # batch and expiry read off each strip's barcode at the counter (board "Pack order")
            pk["scans"] = {str(k): {"batch": str(v.get("batch", ""))[:24], "exp": str(v.get("exp", ""))[:7]} for k, v in list(sc.items())[:40] if isinstance(v, dict)}
    except ValueError:
        pass
    if "billPhoto" not in pk:
        raise HTTPException(400, "Add a photo of the bill.")
    o.pack = pk
    o.status = "packing"
    o.timeline = (o.timeline or []) + [{"s": "packing", "t": now(), "by": u.email, "note": f"Packed · bill ₹{bill}"}]
    s = my_store(db, u)
    notify(db, o.household_id, "order", "Packed and ready", f"{s.name} packed your order · bill ₹{bill}. It leaves shortly.",
           {"order": o.id, "status": "packing", "kind": "medicine", "store": s.name}, o.member_id or "", "/app")
    return porder(db, o)


@r.post("/orders/{oid}/need-rider")
def need_rider(oid: str, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """No delivery boy free: Urban Health collects the sealed, billed bag from the counter."""
    o = _order(db, u, oid)
    if o.kind != "medicine" or o.status != "packing":
        raise HTTPException(409, "Pack the order first.")
    o.courier = "uh"
    o.timeline = (o.timeline or []) + [{"s": "rider_req", "t": now(), "by": u.email}]
    return porder(db, o)


# ---- refills due (board "Pharmacy · Today": "Refills due this week · Remind") ----------------------------------------------
def _pack_days(name: str) -> int:
    import re
    m = re.search(r"(\d{2,3})\s*(tabs?|tablets?|caps?|capsules?)", name or "", re.I)
    return int(m.group(1)) if m else 0


def refills_due(db: Session, store_id: str, days_ahead: int = 7) -> list[dict]:
    """Families whose long-term medicines from this pharmacy are likely to run out within a week and who have not
    ordered again anywhere since. Worked out from what was delivered; nothing is guessed about their health."""
    from .models import CatalogMed
    rd = {m.name.lower(): m.refill_days for m in db.scalars(select(CatalogMed).where(CatalogMed.refill_days > 0)).all()}
    rows = db.scalars(select(Order).where(Order.store_id == store_id, Order.kind == "medicine", Order.status == "delivered")
                      .order_by(Order.created.desc()).limit(600)).all()
    latest: dict[str, Order] = {}
    for o in rows:
        latest.setdefault(o.household_id, o)
    out, t = [], now()
    for hid, o in latest.items():
        long_term = [i for i in (o.items or []) if i.get("rx")]
        if not long_term:
            continue
        lens = []
        for i in long_term:
            n = rd.get(str(i.get("name", "")).lower()) or _pack_days(str(i.get("name", ""))) * max(1, int(i.get("qty") or 1))
            lens.append(n or 30)
        due = (o.done_at or o.created or t) + min(lens) * 86400
        if not (t - 3 * 86400 <= due <= t + days_ahead * 86400):
            continue
        newer = db.scalar(select(func.count(Order.id)).where(Order.household_id == hid, Order.kind == "medicine", Order.created > o.created))
        if newer:
            continue
        sent = max([x.get("t", 0) for x in (o.timeline or []) if x.get("s") == "refill_reminded"] or [0])
        h = db.get(Household, hid)
        out.append({"order": o.id, "household": hid, "family": (h.name if h else "") or "Family", "due": due,
                    "items": [i.get("name") for i in long_term][:4], "reminded": sent})
    return sorted(out, key=lambda x: x["due"])


@r.get("/refills")
def refills(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = my_store(db, u)
    rows = refills_due(db, s.id) if s.kind == "pharmacy" else []
    return {"due": len(rows), "toRemind": sum(1 for x in rows if now() - x["reminded"] > 6 * 86400), "families": rows}


@r.post("/refills/remind")
def refills_remind(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = my_store(db, u)
    n = 0
    for x in refills_due(db, s.id) if s.kind == "pharmacy" else []:
        if now() - x["reminded"] <= 6 * 86400:
            continue     # one gentle reminder a week at most
        o = db.get(Order, x["order"])
        names = ", ".join(x["items"][:2])
        notify(db, x["household"], "refill", "Time to refill?",
               f"{names} from {s.name} may run out in the next few days. You can reorder in one tap, or ignore this if you have enough.",
               {"order": o.id, "kind": "refill", "store": s.name}, o.member_id or "", "/app",
               wa=("WA_TEMPLATE_REFILL", ["{whose}", "in the next few days"]))
        o.timeline = (o.timeline or []) + [{"s": "refill_reminded", "t": now(), "by": u.email}]
        n += 1
    return {"sent": n}


# ---- Ask (board "Pharmacy · Today": the ask bar) — a question about this shop, answered from its own numbers ------------
class PAskIn(BaseModel):
    q: str


PASK_SYSTEM = ("You help a partner {kind} on Urban Health understand its own week. Answer in at most 3 short sentences, plain "
               "English, using ONLY the JSON numbers given. If they do not answer the question, say so kindly and say which "
               "page in the partner app would. Never invent figures. Families are not named; never try to identify anyone.")


def _snapshot(db: Session, s: Store) -> dict:
    t = now()
    rows = db.scalars(select(Order).where(Order.store_id == s.id, Order.created >= t - 7 * 86400)).all()
    ok = [o for o in rows if o.status not in ("cancelled", "refunded", "returned")]
    sold: dict[str, int] = {}
    for o in ok:
        for i in o.items or []:
            n = str(i.get("name", ""))
            sold[n] = sold.get(n, 0) + int(i.get("qty") or 1)
    top = sorted(sold.items(), key=lambda x: -x[1])[:8]
    by_day: dict[str, int] = {}
    for o in ok:
        d = time.strftime("%a", time.localtime(o.created or t))
        by_day[d] = by_day.get(d, 0) + 1
    low = []
    if s.kind == "pharmacy":
        low = [{"name": i.name, "stock": i.stock} for i in db.scalars(select(StoreItem).where(StoreItem.store_id == s.id, StoreItem.stock <= 10)).all()][:10]
    return {"store": s.name, "kind": s.kind, "last7days": {"orders": len(rows), "completed": sum(1 for o in ok if o.status in ("delivered", "ready")),
            "cancelled": len(rows) - len(ok), "revenue": sum(int(o.total or 0) for o in ok), "byDay": by_day},
            "topItems": [{"name": n, "qty": q} for n, q in top], "lowStock": low, "rating": s.rating, "ratings": s.rating_n}


@r.post("/ask")
def partner_ask(body: PAskIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    q = (body.q or "").strip()[:300]
    if len(q) < 2:
        raise HTTPException(400, "Type a question.")
    s = my_store(db, u)
    snap = _snapshot(db, s)
    from . import ai as AI
    if AI.available():
        try:
            import json
            r2 = AI.create(max_tokens=300, system=PASK_SYSTEM.format(kind=s.kind),
                           messages=[{"role": "user", "content": f"Numbers:\n{json.dumps(snap)[:8000]}\n\nQuestion: {q}"}])
            text = "".join(b.text for b in r2.content if getattr(b, "type", "text") == "text").strip()
            if text:
                return {"answer": text[:900], "ai": True}
        except Exception as e:  # noqa: BLE001
            print(f"[partner.ask] {type(e).__name__}: {str(e)[:160]}", flush=True)
    w = snap["last7days"]
    top = ", ".join(f"{x['name']} ({x['qty']})" for x in snap["topItems"][:3]) or "nothing yet"
    return {"answer": f"In the last 7 days: {w['orders']} orders, {w['completed']} completed, ₹{w['revenue']:,} in sales. Most sold: {top}.", "ai": False}


@r.get("/people")
def people(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    """Everyone who signs in for this store (and, for an owner of several, every branch): role, branch, last in."""
    if u.role not in ("owner", "manager"):
        raise HTTPException(403, "The team list is for the owner and managers.")
    s = my_store(db, u)
    stores = [s]
    own = (s.owner_email or "").strip().lower()
    if u.role == "owner" and own:
        stores = db.scalars(select(Store).where(func.lower(Store.owner_email) == own, Store.kind == s.kind)).all() or [s]
    names = {x.id: x.area or x.name for x in stores}
    rows = db.scalars(select(PartnerUser).where(PartnerUser.store_id.in_(list(names))).order_by(PartnerUser.role, PartnerUser.name)).all()
    out = []
    for p in rows:
        real = "" if p.email.endswith(".invalid") else p.email
        out.append({"id": p.id, "name": p.name or real or p.phone, "role": p.role, "regNo": p.reg_no or "", "branch": names.get(p.store_id, ""),
                    "here": p.store_id == s.id, "lastIn": p.last_login, "active": p.active, "you": p.id == u.id, "invited": bool(p.invite_hash) and not p.pw_hash})
    return {"people": out, "branches": len(stores)}
