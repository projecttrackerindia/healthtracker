"""Accounts: sign up, sign in with a passkey, a password (+ optional two-step code) or a one-time code; recovery; sessions.

Security model
* Sessions: random 256-bit token in an HttpOnly, SameSite=Lax cookie (Secure on HTTPS); only its SHA-256 is stored.
* CSRF: every state-changing call must carry the header `X-THT: 1` (a cross-site form cannot set it) and JSON.
* Passwords: policy in passwords.py, scrypt hashes, breach check, 5 failures → 15-minute lock.
* One-time codes: 6 digits, HMAC-hashed, 10-minute expiry, 5 attempts, 45 s resend gap, 6 per hour per address.
* Passkeys: WebAuthn (FIDO2) with discoverable credentials and user verification; the RP ID is the site's host name.
* Answers never reveal whether an address has an account, except at sign-up (to offer "sign in instead").
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from webauthn import (generate_authentication_options, generate_registration_options, options_to_json,
                      verify_authentication_response, verify_registration_response)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor, ResidentKeyRequirement,
                                      UserVerificationRequirement)

from . import messaging, passwords
from .fieldcrypt import email_key, phone_key
from .db import get_db
from .models import AuthFlow, AuthSession, OtpCode, Passkey, User, now
from .security import SECRET

r = APIRouter(prefix="/api/v1/auth")
COOKIE = "tht_s"
SESSION_DAYS = 30
RP_NAME = "Urban Health"

# ---- rate limiting ---------------------------------------------------------------------------------------------------
# Two layers, and both earn their place.
#
# The in-process deque is first because it is free, and because it is the only thing still standing when the
# database is unreachable — a limiter that raises 500 on a database blip takes sign-in down with it, which is
# a worse outage than the one it was guarding against.
#
# The shared counter is second because the in-process one is per container. Eight attempts per container is
# eight times eight across eight containers, which is the whole reason the service has been pinned to a single
# instance. This is what unpins it.
_HITS: dict[str, deque] = defaultdict(deque)
TOO_MANY = "Too many attempts. Please wait a few minutes and try again."
_SWEPT = 0.0


TRUSTED_PROXY_HOPS = max(0, int(os.getenv("TRUSTED_PROXY_HOPS", "1") or 0))


def client_ip(request: Request) -> str:
    """The caller's address, as seen by OUR proxy — never the left-most X-Forwarded-For entry, which the caller writes.
    Each trusted proxy appends the address it saw, so with N proxies in front of us the real client is the N-th entry from
    the right. TRUSTED_PROXY_HOPS=1 fits Railway and Cloud Run; 0 means no proxy (use the socket address)."""
    direct = request.client.host if request.client else "?"
    if not TRUSTED_PROXY_HOPS:
        return direct
    parts = [x.strip() for x in request.headers.get("x-forwarded-for", "").split(",") if x.strip()]
    return parts[-TRUSTED_PROXY_HOPS] if len(parts) >= TRUSTED_PROXY_HOPS else direct



TERMS_VERSION = os.getenv("TERMS_VERSION", "2026-11")


def record_consent(db, request: Request, u, via: str) -> None:
    """Sign-up consent, kept as evidence: terms, privacy notice and processing of health data (DPDP Act 2023)."""
    from .models import ConsentLog
    iph = hashlib.sha256((client_ip(request) + os.getenv("SECRET_KEY", "")).encode()).hexdigest()
    for k in ("terms", "privacy", "health_data"):
        db.add(ConsentLog(user_id=u.id, kind=k, version=TERMS_VERSION, granted=True, via=via, ip_hash=iph))

def _local(k: str, n: int, per: int) -> bool:
    """The per-container view. True when this container alone has already seen too many."""
    q, t = _HITS[k], time.time()
    while q and q[0] < t - per:
        q.popleft()
    if not q:
        # Drop the key rather than leaving an empty deque behind: otherwise the dict grows one entry per
        # attacking address and nothing ever removes it.
        _HITS.pop(k, None)
        q = _HITS[k]
    if len(q) >= n:
        return True
    q.append(t)
    return False


def _shared(k: str, n: int, per: int) -> bool:
    """The view across every container. Falls open on a database error, because the local layer still holds."""
    global _SWEPT
    from .db import engine, session
    from .models import RateHit

    t = int(time.time())
    try:
        with session() as db:
            q = db.query(RateHit).filter(RateHit.k == k)
            if engine.dialect.name == "postgresql":
                # Serialise the read-modify-write; without it two containers can both read 7 and both write 8.
                q = q.with_for_update()
            row = q.one_or_none()
            hits = [x for x in (row.hits if row else []) if x > t - per]
            if len(hits) >= n:
                if row:
                    row.seen = t
                return True
            hits.append(t)
            if row:
                row.hits, row.seen = hits, t
            else:
                db.add(RateHit(k=k, hits=hits, seen=t))

            # Sweep now and then, in the same transaction, so the table does not grow a row per address seen.
            if t - _SWEPT > 900:
                _SWEPT = t
                db.query(RateHit).filter(RateHit.seen < t - 86400).delete(synchronize_session=False)
            return False
    except HTTPException:
        raise
    except Exception as e:
        print("[limit] shared counter unavailable:", type(e).__name__, str(e)[:120], flush=True)
        return None   # unknown: limit() decides whether that is safe for this key


# Keys that guard sign-in, codes and account recovery. If the shared counter cannot be read we must not wave these
# through on the strength of one container's view (an attacker spread across containers gets N× the budget).
STRICT_KEYS = {"pwlogin", "verify", "otp", "rsms", "google", "reset", "signup", "pwacct", "contact"}


def limit(request: Request, key: str, n: int, per: int, subject: str = ""):
    """subject: count against something other than the address (an account, a phone number) instead, so spreading
    requests over many addresses does not multiply the allowance."""
    ip = client_ip(request)
    # With a subject, count only the subject: the caller already applies its own per-address limit, and counting the
    # address here too would let one busy network (an office, a carrier NAT) exhaust everyone's allowance.
    for k in ([f"{key}#{hashlib.sha256(subject.encode()).hexdigest()[:24]}"] if subject else [f"{key}:{ip}"]):
        if _local(k, n, per):
            raise HTTPException(429, TOO_MANY)
        hit = _shared(k, n, per)
        if hit is None and key.split(":")[0] in STRICT_KEYS:
            # stricter local fallback instead of failing open: half the budget on this container alone
            prod = os.getenv("APP_ENV", "production") == "production"
            if prod and _local(k + ":degraded", max(1, n // 2), per):
                raise HTTPException(429, TOO_MANY)
        elif hit:
            raise HTTPException(429, TOO_MANY)
    return ip


# ---- the same two layers, counting failures instead of attempts ------------------------------------------------------
# A sign-in page is different from the endpoints above: somebody who keeps signing in correctly is not an
# attacker, and locking them out for it is a fault. So these three count only what went wrong.
def _peek(k: str, n: int, per: int) -> bool:
    t = time.time()
    q = _HITS.get(k)
    if q:
        while q and q[0] < t - per:
            q.popleft()
        if len(q) >= n:
            return True
    from .db import session
    from .models import RateHit

    try:
        with session() as db:
            row = db.get(RateHit, k)
            if not row:
                return False
            return len([x for x in row.hits if x > t - per]) >= n
    except Exception:
        return False


def guard(request: Request, key: str, n: int, per: int) -> str:
    """Refuse an address that has already failed too often. Counts nothing itself."""
    ip = client_ip(request)
    if _peek(f"{key}:{ip}", n, per):
        raise HTTPException(429, TOO_MANY)
    return ip


def fail(request: Request, key: str, per: int) -> None:
    """One wrong password. Recorded in both layers; a very large n so neither refuses the write itself."""
    k = f"{key}:{client_ip(request)}"
    _local(k, 10 ** 6, per)
    _shared(k, 10 ** 6, per)


def clear(request: Request, key: str) -> None:
    """They got in. Forget the near misses, so a fat-fingered morning does not lock out the afternoon."""
    k = f"{key}:{client_ip(request)}"
    _HITS.pop(k, None)
    from .db import session
    from .models import RateHit

    try:
        with session() as db:
            row = db.get(RateHit, k)
            if row:
                db.delete(row)
    except Exception:
        pass


def csrf(request: Request):
    if request.method in ("POST", "PUT", "DELETE", "PATCH") and request.headers.get("x-tht") != "1":
        raise HTTPException(403, "missing request header")


def norm_id(s: str) -> tuple[str, str]:
    """('email'|'phone', normalised) or raises."""
    s = (s or "").strip()
    if "@" in s:
        e = s.lower()
        if not re.fullmatch(r"[^@\s]{1,64}@[^@\s]+\.[a-z]{2,}", e):
            raise HTTPException(400, "Enter a valid email address")
        return "email", e
    d = re.sub(r"[\s()-]", "", s)
    if d.startswith("00"):
        d = "+" + d[2:]
    if re.fullmatch(r"[6-9]\d{9}", d):
        d = "+91" + d
    elif re.fullmatch(r"0[6-9]\d{9}", d):
        d = "+91" + d[1:]
    if not re.fullmatch(r"\+\d{10,15}", d):
        raise HTTPException(400, "Enter a valid email or mobile number")
    return "phone", d


def find_user(db: Session, ident: str) -> User | None:
    kind, v = norm_id(ident)
    u = db.scalar(select(User).where(((User.email_ix == email_key(v)) if kind == "email" else (User.phone_ix == phone_key(v)))))
    if not u and kind == "phone" and v:
        u = db.scalar(select(User).where(User.recovery_ix == phone_key(v)))   # the backup mobile also gets sign-in codes
    return u


def rp(request: Request) -> tuple[str, str | list[str]]:
    """Relying-party id and expected origin(s) for passkeys.

    Passkeys are bound to the domain they were made on. `RP_ID` names the canonical domain, but when the app is opened on another
    host that serves it (the Railway domain before the custom domain is attached, a staging host), that host must be the RP — a
    canonical RP_ID there makes every passkey call fail with a SecurityError. So: RP_ID applies only when the request host is it
    or a subdomain of it; otherwise the request host is the RP and its own origin is the expected origin.
    """
    rp_id = (os.getenv("RP_ID") or "").strip().lower()
    if rp_id and os.getenv("APP_ENV", "production") == "production":
        # Production: never derive the RP or the expected origin from request headers.
        allowed = [o.strip() for o in (os.getenv("APP_ORIGIN") or f"https://{rp_id}").split(",") if o.strip()]
        return rp_id, allowed
    req_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "localhost").split(":")[0].lower()
    canonical = bool(rp_id) and (req_host == rp_id or req_host.endswith("." + rp_id))
    host = rp_id if canonical else req_host
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    own = f"{proto}://{(request.headers.get('x-forwarded-host') or request.headers.get('host') or host)}"
    if canonical and os.getenv("APP_ORIGIN"):  # comma-separated list allowed, e.g. https://urbanhealth.in,https://www.urbanhealth.in
        allowed = [o.strip() for o in os.getenv("APP_ORIGIN").split(",") if o.strip()]
        if own not in allowed:
            allowed.append(own)
        return host, allowed
    origin = request.headers.get("origin") or own
    return host, origin


def code_hash(target: str, code: str) -> str:
    return hmac.new(SECRET.encode(), f"{target}|{code}".encode(), hashlib.sha256).hexdigest()


def tok_hash(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def secure(request: Request) -> bool:
    return request.headers.get("x-forwarded-proto", request.url.scheme) == "https"


# ---------------------------------------------------------------------------------------------------------------------
IDLE_SECONDS = int(os.getenv("SESSION_IDLE_MINUTES", "30")) * 60


def current_user(request: Request, db: Session) -> User | None:
    t = request.cookies.get(COOKIE)
    if not t:
        return None
    s = db.get(AuthSession, tok_hash(t))
    if not s or s.expires < now():
        return None
    u = db.get(User, s.user_id)
    if not u or u.disabled:
        return None
    if now() - s.last_seen > IDLE_SECONDS:  # signed out after 30 minutes without a request (health data on a shared or lost phone)
        db.delete(s)
        return None
    if now() - s.last_seen > 60:
        s.last_seen = now()
    return u


def need_user(request: Request, db: Session = Depends(get_db, scope="function")) -> User:
    u = current_user(request, db)
    if not u:
        raise HTTPException(401, "Please sign in")
    return u


def device_label(ua: str) -> str:
    ua = ua or ""
    if "iPhone" in ua: return "iPhone"
    if "iPad" in ua: return "iPad"
    if "Android" in ua: return "Android phone"
    if "Macintosh" in ua: return "Mac"
    if "Windows" in ua: return "Windows computer"
    return "a new device"


def _new_device_alert(db: Session, u: User, ua: str):
    """Tell the person's other phones when their account is opened on a kind of device it has not used before."""
    try:
        prev = db.scalars(select(AuthSession.ua).where(AuthSession.user_id == u.id)).all()
        if not prev or not getattr(u, "household_id", ""):
            return
        dev = device_label(ua)
        if any(device_label(x) == dev for x in prev):
            return
        # sessions end after 10 idle minutes, so "no live session on this kind of device" is not "new": a device
        # that already alerted this account in the last 180 days is a known one
        from .models import Notice
        title = f"New sign-in on {dev}"
        # titles are encrypted at rest (api/fieldcrypt.py), so compare after reading, not in SQL
        seen = db.scalars(select(Notice).where(Notice.to_user == u.id, Notice.kind == "security", Notice.t > now() - 180 * 86400)
                          .order_by(Notice.t.desc()).limit(200)).all()
        if any(n.title == title for n in seen):
            return
        from .inbox import notify
        notify(db, u.household_id, "security", title,
               "If this wasn't you, open Settings › Sign-in and security and sign that device out.", to_user=u.id, url="/app#security")
    except Exception as e:   # sign-in never fails because of the alert
        print("[auth] new device alert failed:", type(e).__name__, flush=True)


def start_session(request: Request, response: Response, db: Session, u: User, method: str) -> dict:
    t = secrets.token_urlsafe(32)
    _new_device_alert(db, u, request.headers.get("user-agent", ""))
    db.add(AuthSession(id=tok_hash(t), user_id=u.id, expires=now() + SESSION_DAYS * 86400, method=method,
                       ua=request.headers.get("user-agent", "")[:200], ip=(request.client.host if request.client else "")[:64]))
    u.last_login, u.failed, u.locked_until = now(), 0, None
    from .ops import security
    security(db, "signin:" + method[:14], u.id, request)
    response.set_cookie(COOKIE, t, max_age=SESSION_DAYS * 86400, httponly=True, secure=secure(request), samesite="lax", path="/")
    return me_json(u)


def me_json(u: User) -> dict:
    return {"user": {"id": u.id, "name": u.name, "email": u.email, "phone": u.phone, "emailVerified": u.email_verified, "phoneVerified": u.phone_verified,
                     "hasPassword": bool(u.pw_hash), "twoStep": u.two_step, "authApp": bool(u.totp_secret), "passkeys": len(u.passkeys), "created": u.created,
                     "verified": bool(u.email_verified and (u.phone_verified or u.aadhaar_verified)), "nameNext": name_next(u),
                     "aadhaarVerified": u.aadhaar_verified, "aadhaarLast4": u.aadhaar_last4 or "", "dob": _iso_dob(u.aadhaar_dob),
                     "recoveryPhone": u.recovery_phone or ""}}


def _iso_dob(d: str) -> str:
    m = re.match(r"^(\d{2})-(\d{2})-(\d{4})$", d or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else (d or "")


def otp_target(target: str) -> str:
    """Where a one-time code went, as a keyed hash: the codes table never holds an email or mobile readable (13 Dec 2026)."""
    from .fieldcrypt import email_key, phone_key
    t = (target or "").strip()
    return "h:" + ((email_key(t) if "@" in t else phone_key(t)) or "")


def new_flow(db: Session, kind: str, minutes: int = 10, **kw) -> AuthFlow:
    db.query(AuthFlow).filter(AuthFlow.expires < now()).delete()
    f = AuthFlow(id=secrets.token_urlsafe(24), kind=kind, expires=now() + minutes * 60, **kw)
    db.add(f)
    return f


def get_flow(db: Session, fid: str, kind: str) -> AuthFlow:
    f = db.get(AuthFlow, fid or "")
    if not f or f.kind != kind or f.expires < now():
        raise HTTPException(400, "This step has expired. Please start again.")
    return f


def send_code(request: Request, db: Session, target: str, kind: str, purpose: str, email_to: str = "") -> dict:
    """Create and deliver a code. Returns {'demo': code} only when OTP_DEMO=1.
    A mobile code goes by WhatsApp (then SMS when there is one). email_to: deliver this mobile's code to that email instead
    ("Didn't get it? Send it to my email"). If every mobile route fails and the account has an email, the code goes there."""
    tk = otp_target(target)
    limit(request, "otp:target", 8, 3600, subject=tk)
    hour = db.scalar(select(func.count(OtpCode.id)).where(OtpCode.target == tk, OtpCode.created > now() - 3600)) or 0
    last = db.scalar(select(func.max(OtpCode.created)).where(OtpCode.target == tk)) or 0
    if now() - last < 45:
        raise HTTPException(429, f"Please wait {45 - (now() - last)} seconds before asking for another code.")
    if hour >= 6:
        raise HTTPException(429, "Too many codes requested for this address. Try again in an hour.")
    ready = messaging.email_ready() if (kind == "email" or email_to) else messaging.sms_ready()
    if not ready and not messaging.demo():
        raise HTTPException(503, ("Email" if kind == "email" else "SMS") + " codes are not set up on this server yet. Use a passkey or password.")
    code = f"{secrets.randbelow(10 ** 6):06d}"
    db.query(OtpCode).filter(OtpCode.target == tk, OtpCode.purpose == purpose, OtpCode.used == False).update({"used": True})  # noqa: E712
    db.add(OtpCode(target=tk, purpose=purpose, code_hash=code_hash(target, code), expires=now() + 600, ip=(request.client.host if request.client else "")[:64]))
    if kind == "phone" and messaging.sms_mode() == "firebase" and not messaging.demo():
        # Firebase sends the SMS from the browser and checks the digits; the row above only carries the rate limits.
        # The browser comes back with an ID token instead of a code (verify_code below).
        return {"firebase": True, "phone": target}
    via = ""
    if ready:
        try:
            if email_to:
                messaging.send_email(email_to, code, purpose)
                via = "email"
            else:
                via = messaging.send_email(target, code, purpose) if kind == "email" else messaging.send_sms(target, code)
        except Exception as e:
            print("[auth] delivery failed:", str(e)[:200], flush=True)
            backup = _backup_email(db, target) if kind == "phone" and not email_to and messaging.email_ready() else ""
            try:
                if not backup:
                    raise RuntimeError("no backup")
                messaging.send_email(backup, code, purpose)   # the same code, so the mobile flow still checks it
                via, email_to = "email", backup
            except Exception:
                if not messaging.demo():
                    raise HTTPException(502, "We could not send the code right now. Please try again shortly, or use your email.")
    out = {"wa": True} if via == "whatsapp" else {"viaEmail": True, "sentTo": masked("email", email_to)} if via == "email" and kind == "phone" else {}
    return {**out, "demo": code} if messaging.demo() else out


def _backup_email(db: Session, phone: str) -> str:
    """The verified-or-not email on the account that uses this mobile, for a code WhatsApp could not deliver."""
    u = find_user(db, phone)
    return (u.email or "") if u and not u.disabled else ""


def check_code(db: Session, target: str, purpose: str, code: str) -> bool:
    c = db.scalar(select(OtpCode).where(OtpCode.target == otp_target(target), OtpCode.purpose == purpose, OtpCode.used == False).order_by(OtpCode.created.desc()))  # noqa: E712
    if not c or c.expires < now():
        raise HTTPException(400, "The code has expired. Ask for a new one.")
    if c.attempts >= 5:
        c.used = True
        db.commit()  # failed attempts must persist although the request ends in an error
        raise HTTPException(400, "Too many wrong codes. Ask for a new one.")
    c.attempts += 1
    if not hmac.compare_digest(c.code_hash, code_hash(target, re.sub(r"\D", "", code or ""))):
        left = 5 - c.attempts
        db.commit()
        raise HTTPException(400, f"That code is not right. {left} attempt{'s' if left != 1 else ''} left.")
    c.used = True
    return True


def verify_code(db: Session, target: str, purpose: str, body: "FlowCode") -> bool:
    """A 6-digit code of ours, or — for a mobile number when Firebase is the SMS channel — a Firebase ID token that certifies that number,
    or a reverse SMS: a text with a one-use phrase that arrived from this very number (see rsms_* below)."""
    if body.rsms:
        rf = db.get(AuthFlow, body.rsms)
        if not rf or rf.kind != "rsms" or rf.expires < now() or (rf.data or {}).get("target") != target or (rf.data or {}).get("purpose") != purpose:
            raise HTTPException(400, "This step has expired. Send a new text.")
        if (rf.data or {}).get("state") != "ok":
            raise HTTPException(400, "Your text has not arrived yet. Send it, then wait a few seconds.")
        db.delete(rf)   # one use only
        return True
    if body.firebaseToken and target.startswith("+") and messaging.sms_mode() == "firebase":
        c = db.scalar(select(OtpCode).where(OtpCode.target == otp_target(target), OtpCode.purpose == purpose, OtpCode.used == False).order_by(OtpCode.created.desc()))  # noqa: E712
        if not c or c.expires < now():
            raise HTTPException(400, "This step has expired. Ask for a new code.")
        if c.attempts >= 5:
            c.used = True
            db.commit()
            raise HTTPException(400, "Too many wrong codes. Ask for a new one.")
        if messaging.firebase_phone(body.firebaseToken) != target:
            c.attempts += 1
            db.commit()
            raise HTTPException(400, "That code is not right. Ask for a new one and try again.")
        c.used = True
        return True
    return check_code(db, target, purpose, body.code)


def masked(kind: str, v: str) -> str:
    if kind == "email":
        a, _, d = v.partition("@")
        return a[:2] + "•••" + "@" + d
    return v[:3] + " ••••• " + v[-3:]


# ---------------------------------------------------------------------------------------------------------------------
@r.get("/config")
def config(request: Request):
    host, origin = rp(request)
    return {"passkeys": True, "email": messaging.email_ready(), "sms": messaging.sms_ready() or (messaging.demo() and messaging.phone_codes()),
            "phoneCodes": messaging.phone_codes(), "demo": messaging.demo(), "rpId": host,
            "policy": {"min": 12, "max": 128}, "rsms": rsms_ready(), "firebase": messaging.firebase_web_config(), "google": os.getenv("GOOGLE_CLIENT_ID", "") or None}


@r.get("/me")
def me(request: Request, db: Session = Depends(get_db, scope="function")):
    u = current_user(request, db)
    return me_json(u) if u else {"user": None}


class PwCheck(BaseModel):
    password: str
    name: str = ""
    email: str = ""
    phone: str = ""


@r.post("/password/check", dependencies=[Depends(csrf)])
def password_check(body: PwCheck, request: Request):
    limit(request, "pwcheck", 40, 60)
    issues = passwords.check(body.password, body.name, body.email, body.phone)
    n = passwords.pwned(body.password) if not issues else 0
    if n:
        issues.append(f"This password has appeared in {n:,} data breaches. Choose another.")
    return {"ok": not issues, "issues": issues, "breached": n}


# ---- sign up ---------------------------------------------------------------------------------------------------------
class Signup(BaseModel):
    name: str
    email: str = ""
    phone: str = ""
    password: str
    terms: bool = False
    verify: str = "otp"   # otp: mobile one-time code · aadhaar: identity through DigiLocker (name and date of birth come from Aadhaar)
    method: str = "code"  # code · rsms: the mobile is verified by a text the person sends us


@r.post("/signup/start", dependencies=[Depends(csrf)])
def signup_start(body: Signup, request: Request, db: Session = Depends(get_db, scope="function")):
    limit(request, "signup", 8, 600)
    name = re.sub(r"\s+", " ", body.name).strip()[:80]
    if len(name) < 2:
        raise HTTPException(400, "Please enter your name")
    if not body.terms:
        raise HTTPException(400, "Please accept the terms and privacy policy")
    email = norm_id(body.email)[1] if body.email.strip() else None
    phone = norm_id(body.phone)[1] if body.phone.strip() else None
    if email and "@" not in email or phone and "@" in phone:
        raise HTTPException(400, "Check the email and mobile fields")
    if not phone:
        raise HTTPException(400, "Please enter your mobile number")
    if not email:
        raise HTTPException(400, "Please enter your email address")
    if email and db.scalar(select(User.id).where(User.email_ix == email_key(email))) or phone and db.scalar(select(User.id).where(User.phone_ix == phone_key(phone))):
        raise HTTPException(409, "An account with this email or mobile already exists. Sign in instead.")
    issues = passwords.check(body.password, name, email or "", phone or "")
    n = passwords.pwned(body.password) if not issues else 0
    if n:
        issues.append(f"This password has appeared in {n:,} data breaches. Choose another.")
    if issues:
        raise HTTPException(400, issues[0])
    verify = "aadhaar" if body.verify == "aadhaar" else "otp"
    if verify == "aadhaar":
        from .digilocker import enabled as dl_enabled
        if not dl_enabled():
            raise HTTPException(400, "Aadhaar verification through DigiLocker opens soon; please verify your mobile number by OTP for now.")
    kind, target = ("email", email) if email and (messaging.email_ready() or messaging.demo() or not phone) else ("phone", phone)
    method = "rsms" if body.method == "rsms" and rsms_ready() else "code"
    f = new_flow(db, "signup", 15, data={"name": name, "email": email, "phone": phone, "pw": passwords.hash_pw(body.password), "kind": kind, "target": target, "verify": verify, "method": method})
    out = {"rsms": True} if kind == "phone" and method == "rsms" else send_code(request, db, target, kind, "signup")
    return {"flow": f.id, "sentTo": masked(kind, target), "channel": kind, **out}


class FlowCode(BaseModel):
    flow: str
    code: str = ""
    firebaseToken: str = ""   # Firebase Phone Authentication: the browser's ID token stands in for the code
    rsms: str = ""            # reverse SMS: the id of a verified text the person sent us from this number
    wa: bool = False          # ticked "Also send my reminders and updates on WhatsApp" (an opt-in; never assumed)


@r.post("/signup/verify", dependencies=[Depends(csrf)])
def signup_verify(body: FlowCode, request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    limit(request, "verify", 20, 600)
    f = get_flow(db, body.flow, "signup")
    d = f.data
    verify_code(db, d["target"], "signup", body)
    if d["email"] and db.scalar(select(User.id).where(User.email_ix == email_key(d["email"]))) or d["phone"] and db.scalar(select(User.id).where(User.phone_ix == phone_key(d["phone"]))):
        raise HTTPException(409, "This account already exists. Sign in instead.")
    u = User(name=d["name"], email=d["email"], phone=d["phone"], pw_hash=d["pw"], pw_changed=now(),
             email_verified=d["kind"] == "email", phone_verified=d["kind"] == "phone",
             two_step=bool(messaging.email_ready() or messaging.sms_ready()))  # an account unlocks the family's health data: password alone is not enough
    db.add(u)
    db.delete(f)
    db.flush()
    record_consent(db, request, u, "password")
    out = start_session(request, response, db, u, "otp")
    if d.get("verify") == "aadhaar" and d["kind"] == "email":
        # the person chose Aadhaar instead of a mobile code: the next step is DigiLocker; name and date of birth then come from Aadhaar
        out["aadhaarNext"] = {"start": "/api/v1/digilocker/start", "provider": "DigiLocker"}
        return out
    # both contacts are verified at sign-up: the second one follows at once when that channel can send codes
    other_kind = "phone" if d["kind"] == "email" else "email"
    other = d[other_kind]
    if other and (messaging.demo() or (messaging.sms_ready() if other_kind == "phone" else messaging.email_ready())):
        try:
            cf = new_flow(db, "contact", 10, user_id=u.id, data={"kind": other_kind, "target": other})
            sent = {"rsms": True} if other_kind == "phone" and d.get("method") == "rsms" and rsms_ready() else send_code(request, db, other, other_kind, "contact")
            out["verifyNext"] = {"flow": cf.id, "channel": other_kind, "sentTo": masked(other_kind, other), **sent}
        except HTTPException:
            pass  # rate-limited or provider down: the app offers verification from the account page instead
    return out


# ---- password sign-in (+ optional two-step) --------------------------------------------------------------------------
class PwLogin(BaseModel):
    id: str
    password: str


@r.post("/password/login", dependencies=[Depends(csrf)])
def password_login(body: PwLogin, request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    limit(request, "pwlogin", 20, 600)
    u = find_user(db, body.id)
    bad = HTTPException(400, "Wrong email/mobile or password.")
    if not u or not u.pw_hash:
        passwords.verify_pw(body.password, "scrypt$16$8$2$AAAAAAAAAAAAAAAAAAAAAA==$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")  # equal timing
        raise bad
    if u.disabled:
        raise HTTPException(403, "This account is disabled. Contact support.")
    limit(request, "pwacct", 30, 3600, subject=u.id)   # per account, whatever address the guesses come from
    locked = bool(u.locked_until and u.locked_until > now())
    if not passwords.verify_pw(body.password, u.pw_hash):
        from .ops import security
        u.failed += 1
        security(db, "password:wrong", u.id, request)
        if u.failed >= 5:
            # each new lock in a day lasts longer: 15 min, 1 h, then 24 h
            from .models import SecurityEvent
            recent = db.scalar(select(func.count()).select_from(SecurityEvent).where(
                SecurityEvent.user_id == u.id, SecurityEvent.kind == "locked", SecurityEvent.t > now() - 86400)) or 0
            u.locked_until, u.failed = now() + (900, 3600, 86400)[min(recent, 2)], 0
            security(db, "locked", u.id, request)
            warn = "Urban Health: someone entered a wrong password for your account 5 times, so password sign-in is paused. If this wasn't you, sign in with a code and change your password."
            try:
                if u.email:
                    messaging.mail(u.email, "Your Urban Health account was locked", warn)
                elif u.phone:
                    messaging.send_text_sms(u.phone, warn)
            except Exception:
                pass
        db.commit()
        if locked:   # already locked before this guess; the guess that sets the lock answers like any wrong one
            raise HTTPException(429, "Too many wrong passwords on this account. Your password still works, but we'll also send you a code to confirm it's you.")
        raise bad
    if passwords.needs_rehash(u.pw_hash):
        u.pw_hash = passwords.hash_pw(body.password)   # upgrade to today's settings now the password is proven
        db.commit()
    if u.totp_secret and not locked:
        # an authenticator app on their phone: no code is sent, they type the 6 digits it shows
        f = new_flow(db, "step", 10, user_id=u.id, data={"kind": "totp", "target": ""})
        return {"step": f.id, "channel": "app", "sentTo": "your authenticator app"}
    if u.two_step or locked:
        # A lock never shuts the real owner out (that would let anyone lock any account): the right password
        # still works, it just needs a code as well while the lock lasts.
        kind, target = ("email", u.email) if u.email else ("phone", u.phone)
        f = new_flow(db, "step", 10, user_id=u.id, data={"kind": kind, "target": target})
        out = send_code(request, db, target, kind, "step")
        return {"step": f.id, "sentTo": masked(kind, target), "channel": kind, "locked": locked, **out}
    return start_session(request, response, db, u, "password")


@r.post("/step/verify", dependencies=[Depends(csrf)])
def step_verify(body: FlowCode, request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    limit(request, "verify", 20, 600)
    f = get_flow(db, body.flow, "step")
    u = db.get(User, f.user_id)
    if f.data.get("kind") == "totp":
        from . import totp
        limit(request, "totp", 8, 600, subject=f.user_id)
        st = totp.verify(totp.unseal(u.totp_secret), body.code, u.totp_step or 0) if u and u.totp_secret else 0
        if not st:
            raise HTTPException(400, "That code did not match. Use the newest 6 digits in your authenticator app.")
        u.totp_step = st
        db.delete(f)
        return start_session(request, response, db, u, "password+app")
    verify_code(db, f.data["target"], "step", body)
    db.delete(f)
    return start_session(request, response, db, u, "password+otp")


# ---- one-time code sign-in and password reset ------------------------------------------------------------------------
class OtpStart(BaseModel):
    method: str = "code"   # code · rsms (no code is sent: the person sends us a text)
    id: str
    purpose: str = "signin"  # signin | reset


@r.post("/otp/start", dependencies=[Depends(csrf)])
def otp_start(body: OtpStart, request: Request, db: Session = Depends(get_db, scope="function")):
    limit(request, "otp", 10, 600)
    kind, target = norm_id(body.id)
    purpose = "reset" if body.purpose == "reset" else "signin"
    u = find_user(db, body.id)
    if u and purpose == "reset" and u.contact_changed_kind == kind and now() - (u.contact_changed or 0) < 86400:
        until = time.strftime("%d %b, %I:%M %p", time.localtime((u.contact_changed or 0) + 86400))
        raise HTTPException(423, f"This {'email' if kind == 'email' else 'mobile number'} was added to the account less than 24 hours ago, so it cannot reset the password until {until}. Use your other email or mobile.")
    if kind == "phone" and not messaging.phone_codes():
        # no SMS route (7 Dec 2026): the code goes to the email on the account. Every answer is the same whether or not the
        # number has an account, or that account has an email, so a number cannot be tested for an account here.
        mail = (u.email or "") if u and not u.disabled else ""
        f = new_flow(db, "otp", 10, user_id=u.id if u and mail else "", data={"kind": "email", "target": mail, "purpose": purpose, "via": "phone"})
        out = send_code(request, db, mail, "email", purpose) if mail else {}
        return {"flow": f.id, "sentTo": "the email on this account", "channel": "email", "viaEmail": True, **out}   # out carries a code only in local demo mode
    f = new_flow(db, "otp", 10, user_id=u.id if u else "", data={"kind": kind, "target": target, "purpose": purpose})
    out = {}
    if kind == "phone" and body.method == "rsms" and rsms_ready():
        out = {"rsms": True}   # same answer whether or not the account exists
    elif u and not u.disabled:
        out = send_code(request, db, target, kind, purpose)
    elif not u and kind == "phone" and purpose == "signin" and messaging.phone_codes() and (messaging.sms_ready() or messaging.demo()):
        # Board "Welcome": the same mobile number creates the account. The code proves the number; the name comes next.
        f.data = {**f.data, "new": True}
        out = send_code(request, db, target, kind, "signup")
    elif not u and kind == "email" and purpose == "signin" and (messaging.email_ready() or messaging.demo()):
        # an email creates the account the same way while there are no mobile codes (7 Dec 2026)
        f.data = {**f.data, "new": True}
        out = send_code(request, db, target, kind, "signup")
    elif not (messaging.email_ready() if kind == "email" else messaging.sms_ready()) and not messaging.demo():
        raise HTTPException(503, ("Email" if kind == "email" else "SMS") + " codes are not set up on this server yet. Use a passkey or password.")
    elif kind == "phone" and messaging.sms_mode() == "firebase" and not messaging.demo():
        out = {"firebase": True, "phone": target}   # the browser still runs the SMS step, so an unknown number looks like a known one
    # same answer whether or not the account exists
    return {"flow": f.id, "sentTo": masked(kind, target), "channel": kind, **out}


@r.post("/otp/verify", dependencies=[Depends(csrf)])
def otp_verify(body: FlowCode, request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    limit(request, "verify", 20, 600)
    f = get_flow(db, body.flow, "otp")
    if not f.user_id and (f.data or {}).get("new"):
        d = f.data
        verify_code(db, d["target"], "signup", body)
        if find_user(db, d["target"]):
            raise HTTPException(409, "This number now has an account. Sign in instead.")
        f.kind, f.expires = "newacct", now() + 900
        if body.wa and d["kind"] == "phone":
            f.data = {**d, "wa": True}
        return {"newAccount": f.id, "channel": d["kind"], d["kind"]: masked(d["kind"], d["target"])}
    if not f.user_id:
        if body.rsms:
            verify_code(db, f.data["target"], f.data["purpose"], body)
            raise HTTPException(404, "No account uses this number yet. Create one to continue.")
        raise HTTPException(400, "That code is not right. 4 attempts left.")
    d = f.data
    verify_code(db, d["target"], d["purpose"], body)
    u = db.get(User, f.user_id)
    if d["kind"] == "email":
        u.email_verified = True
    else:
        u.phone_verified = True
        if body.wa:
            wa_opt_in(db, u.id)
    if d["purpose"] == "reset":
        f.kind, f.expires = "reset", now() + 600
        return {"reset": f.id}
    db.delete(f)
    return start_session(request, response, db, u, "otp")


def wa_opt_in(db: Session, user_id: str) -> None:
    """The person ticked WhatsApp updates while proving their mobile: reminders and updates may now go there (Settings turns it off)."""
    from .models import NoticePref
    pr = db.get(NoticePref, user_id) or NoticePref(user_id=user_id, prefs={})
    pr.prefs = {**(pr.prefs or {}), "wa": True, "wa_at": now()}
    db.merge(pr)


class NewAcct(BaseModel):
    flow: str
    name: str
    terms: bool = False
    backup: str = ""     # optional email or second mobile, so a lost SIM never means a lost family record


@r.post("/otp/create", dependencies=[Depends(csrf)])
def otp_create(body: NewAcct, request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    limit(request, "signup", 8, 600)
    f = get_flow(db, body.flow, "newacct")
    name = re.sub(r"\s+", " ", body.name).strip()[:80]
    if len(name) < 2:
        raise HTTPException(400, "Please enter your name")
    if not body.terms:
        raise HTTPException(400, "Please accept the terms and privacy policy")
    first = f.data["target"]
    if find_user(db, first):
        raise HTTPException(409, ("This email" if f.data.get("kind") == "email" else "This number") + " already has an account. Sign in instead.")
    if f.data.get("kind") == "email":
        # an email-first account (7 Dec 2026): the mobile number is asked on the same page and saved as given. It is used for
        # SOS and family invites, and is verified by code once mobile codes are back.
        mob = body.backup.strip()
        try:
            mk, mv = norm_id(mob) if mob else ("", "")
        except HTTPException:
            raise HTTPException(400, "Enter a valid mobile number")
        if mk != "phone":
            raise HTTPException(400, "Please enter your mobile number")
        if db.scalar(select(User.id).where((User.phone_ix == phone_key(mv)) | (User.recovery_ix == phone_key(mv)))):
            raise HTTPException(409, "This mobile number is linked to another account.")
        u = User(name=name, email=first, email_verified=True, phone=mv, phone_verified=False, pw_hash="", two_step=False)
        db.add(u)
        db.delete(f)
        db.flush()
        record_consent(db, request, u, "otp")
        out = start_session(request, response, db, u, "otp")
        if messaging.phone_codes():
            try:
                cf = new_flow(db, "contact", 10, user_id=u.id, data={"kind": "phone", "target": mv})
                out["verifyNext"] = {"flow": cf.id, "channel": "phone", "sentTo": masked("phone", mv), **send_code(request, db, mv, "phone", "contact")}
            except HTTPException:
                pass
        return out
    phone = first
    u = User(name=name, phone=phone, phone_verified=True, pw_hash="", two_step=False)
    db.add(u)
    db.delete(f)
    db.flush()
    record_consent(db, request, u, "otp")
    if f.data.get("wa"):
        wa_opt_in(db, u.id)
    out = start_session(request, response, db, u, "otp")
    b = body.backup.strip()
    if b:
        try:
            kind, target = norm_id(b)
            if target and target != phone:
                cf = new_flow(db, "contact", 10, user_id=u.id, data={"kind": "phone2" if kind == "phone" else kind, "target": target})
                out["verifyNext"] = {"flow": cf.id, "channel": kind, "sentTo": masked(kind, target), **send_code(request, db, target, kind, "contact")}
        except HTTPException:
            pass   # the account is made; the backup can be added later from Sign-in and security
    return out


class Reset(BaseModel):
    flow: str
    password: str


@r.post("/password/reset", dependencies=[Depends(csrf)])
def password_reset(body: Reset, request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    limit(request, "reset", 10, 600)
    f = get_flow(db, body.flow, "reset")
    u = db.get(User, f.user_id)
    issues = passwords.check(body.password, u.name, u.email or "", u.phone or "")
    n = passwords.pwned(body.password) if not issues else 0
    if n:
        issues.append(f"This password has appeared in {n:,} data breaches. Choose another.")
    if issues:
        raise HTTPException(400, issues[0])
    u.pw_hash, u.pw_changed = passwords.hash_pw(body.password), now()
    db.query(AuthSession).filter(AuthSession.user_id == u.id).delete()  # sign out everywhere else
    db.delete(f)
    return start_session(request, response, db, u, "otp")


# ---- passkeys --------------------------------------------------------------------------------------------------------
@r.post("/passkey/register/options", dependencies=[Depends(csrf)])
def pk_reg_options(request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    host, _ = rp(request)
    opts = generate_registration_options(
        rp_id=host, rp_name=RP_NAME, user_id=u.webauthn_id.encode(), user_name=u.email or u.phone or u.id, user_display_name=u.name or (u.email or u.phone),
        authenticator_selection=AuthenticatorSelectionCriteria(resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(p.id)) for p in u.passkeys], timeout=120000)
    f = new_flow(db, "reg", 5, user_id=u.id, challenge=bytes_to_base64url(opts.challenge))
    return {"flow": f.id, "options": json.loads(options_to_json(opts))}


class PkVerify(BaseModel):
    flow: str
    credential: dict
    name: str = ""


def device_name(request: Request) -> str:
    ua = request.headers.get("user-agent", "")
    for k, n in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone"), ("Macintosh", "Mac"), ("Windows", "Windows PC"), ("Linux", "Linux")):
        if k in ua:
            return n
    return "This device"


@r.post("/passkey/register/verify", dependencies=[Depends(csrf)])
def pk_reg_verify(body: PkVerify, request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    host, origin = rp(request)
    f = get_flow(db, body.flow, "reg")
    if f.user_id != u.id:
        raise HTTPException(400, "This step has expired. Please start again.")
    try:
        v = verify_registration_response(credential=body.credential, expected_challenge=base64url_to_bytes(f.challenge), expected_rp_id=host,
                                         expected_origin=origin, require_user_verification=True)
    except Exception as e:
        raise HTTPException(400, "The passkey could not be verified: " + str(e)[:120])
    cid = bytes_to_base64url(v.credential_id)
    if db.get(Passkey, cid):
        raise HTTPException(409, "This passkey is already registered.")
    tr = (body.credential.get("response") or {}).get("transports") or []
    db.add(Passkey(id=cid, user_id=u.id, public_key=bytes_to_base64url(v.credential_public_key), sign_count=v.sign_count, transports=tr[:6],
                   name=(body.name or device_name(request))[:80], backed_up=bool(getattr(v, "credential_backed_up", False))))
    db.delete(f)
    db.flush()
    return {"ok": True, **me_json(u)}


class PkStart(BaseModel):
    id: str = ""


@r.post("/passkey/login/options", dependencies=[Depends(csrf)])
def pk_login_options(body: PkStart, request: Request, db: Session = Depends(get_db, scope="function")):
    limit(request, "pklogin", 30, 600)
    host, _ = rp(request)
    allow = []
    if body.id.strip():
        try:
            u = find_user(db, body.id)
        except HTTPException:
            u = None
        if u:
            allow = [PublicKeyCredentialDescriptor(id=base64url_to_bytes(p.id)) for p in u.passkeys]
    opts = generate_authentication_options(rp_id=host, allow_credentials=allow, user_verification=UserVerificationRequirement.REQUIRED, timeout=120000)
    f = new_flow(db, "auth", 5, challenge=bytes_to_base64url(opts.challenge))
    # "known": the account named has at least one passkey. Without it the browser would show its own "scan a QR code / use a
    # security key" sheet (no passkey on this phone yet), which reads as if Face ID or fingerprint were missing. The app asks
    # for a password or code instead and offers to create the passkey right after.
    return {"flow": f.id, "options": json.loads(options_to_json(opts)), "known": bool(allow) if body.id.strip() else None}


@r.post("/passkey/login/verify", dependencies=[Depends(csrf)])
def pk_login_verify(body: PkVerify, request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    limit(request, "pklogin", 30, 600)
    host, origin = rp(request)
    f = get_flow(db, body.flow, "auth")
    pk = db.get(Passkey, body.credential.get("id") or body.credential.get("rawId") or "")
    if not pk:
        raise HTTPException(400, "This passkey is not registered here. It may have been removed; sign in another way.")
    try:
        v = verify_authentication_response(credential=body.credential, expected_challenge=base64url_to_bytes(f.challenge), expected_rp_id=host,
                                           expected_origin=origin, credential_public_key=base64url_to_bytes(pk.public_key),
                                           credential_current_sign_count=pk.sign_count, require_user_verification=True)
    except Exception as e:
        raise HTTPException(400, "The passkey could not be verified: " + str(e)[:120])
    pk.sign_count, pk.last_used = v.new_sign_count, now()
    u = pk.user
    if u.disabled:
        raise HTTPException(403, "This account is disabled. Contact support.")
    db.delete(f)
    return start_session(request, response, db, u, "passkey")


@r.get("/passkeys")
def pk_list(u: User = Depends(need_user)):
    return {"passkeys": [{"id": p.id, "name": p.name, "created": p.created, "lastUsed": p.last_used, "synced": p.backed_up} for p in u.passkeys]}


class Rename(BaseModel):
    name: str


@r.post("/passkeys/{pid}", dependencies=[Depends(csrf)])
def pk_rename(pid: str, body: Rename, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    p = db.get(Passkey, pid)
    if not p or p.user_id != u.id:
        raise HTTPException(404)
    p.name = body.name.strip()[:80] or p.name
    return {"ok": True}


@r.delete("/passkeys/{pid}", dependencies=[Depends(csrf)])
def pk_delete(pid: str, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    p = db.get(Passkey, pid)
    if not p or p.user_id != u.id:
        raise HTTPException(404)
    if len(u.passkeys) == 1 and not u.pw_hash:
        raise HTTPException(400, "This is your only way to sign in. Set a password first.")
    db.delete(p)
    return {"ok": True}


# ---- account settings ------------------------------------------------------------------------------------------------
class PwChange(BaseModel):
    current: str = ""
    new: str


@r.post("/password/change", dependencies=[Depends(csrf)])
def password_change(body: PwChange, request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    limit(request, "pwchange", 10, 600)
    if u.pw_hash and not passwords.verify_pw(body.current, u.pw_hash):
        raise HTTPException(400, "Your current password is not right.")
    issues = passwords.check(body.new, u.name, u.email or "", u.phone or "")
    n = passwords.pwned(body.new) if not issues else 0
    if n:
        issues.append(f"This password has appeared in {n:,} data breaches. Choose another.")
    if issues:
        raise HTTPException(400, issues[0])
    u.pw_hash, u.pw_changed = passwords.hash_pw(body.new), now()
    cur = tok_hash(request.cookies.get(COOKIE, ""))
    db.query(AuthSession).filter(AuthSession.user_id == u.id, AuthSession.id != cur).delete()
    return {"ok": True}


class Toggle(BaseModel):
    on: bool


@r.post("/two-step", dependencies=[Depends(csrf)])
def two_step(body: Toggle, u: User = Depends(need_user)):
    if body.on and not ((u.email and messaging.email_ready()) or (u.phone and messaging.sms_ready()) or messaging.demo()):
        raise HTTPException(400, "Codes cannot be sent from this server yet, so two-step sign-in cannot be switched on.")
    u.two_step = body.on
    return me_json(u)


# ---- authenticator app (TOTP) -----------------------------------------------------------------------------------------
@r.post("/totp/setup", dependencies=[Depends(csrf)])
def totp_setup(u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    """A new secret for the authenticator app, held in a 10-minute flow until the first code proves it was added."""
    from . import totp
    if not u.pw_hash:
        raise HTTPException(400, "Set a password first. The authenticator code is asked after the password.")
    sec = totp.new_secret()
    f = new_flow(db, "totp", 10, user_id=u.id, data={"s": totp.seal(sec)})
    acct = u.email or u.phone or "Urban Health"
    return {"flow": f.id, "secret": sec, "uri": totp.uri(sec, acct), "qr": totp.qr_svg(totp.uri(sec, acct))}


class TotpIn(BaseModel):
    flow: str = ""
    code: str


@r.post("/totp/enable", dependencies=[Depends(csrf)])
def totp_enable(body: TotpIn, request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    from . import totp
    limit(request, "totp", 8, 600, subject=u.id)
    f = get_flow(db, body.flow, "totp")
    if f.user_id != u.id:
        raise HTTPException(400, "This step has expired. Please start again.")
    st = totp.verify(totp.unseal(f.data["s"]), body.code)
    if not st:
        raise HTTPException(400, "That code did not match. Check the time on your phone and try the newest code.")
    u.totp_secret, u.totp_step = f.data["s"], st
    db.delete(f)
    from .ops import security
    security(db, "totp:on", u.id, request)
    return me_json(u)


@r.post("/totp/disable", dependencies=[Depends(csrf)])
def totp_disable(body: TotpIn, request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    from . import totp
    limit(request, "totp", 8, 600, subject=u.id)
    if u.totp_secret and not totp.verify(totp.unseal(u.totp_secret), body.code, u.totp_step or 0):
        raise HTTPException(400, "Enter the current code from your authenticator app to turn it off.")
    u.totp_secret, u.totp_step = "", 0
    from .ops import security
    security(db, "totp:off", u.id, request)
    return me_json(u)


@r.get("/sessions")
def sessions(request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    cur = tok_hash(request.cookies.get(COOKIE, ""))
    rows = db.scalars(select(AuthSession).where(AuthSession.user_id == u.id, AuthSession.expires > now()).order_by(AuthSession.last_seen.desc())).all()
    return {"sessions": [{"id": s.id[:12], "current": s.id == cur, "method": s.method, "ua": s.ua, "created": s.created, "lastSeen": s.last_seen} for s in rows]}


@r.post("/logout", dependencies=[Depends(csrf)])
def logout(request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    t = request.cookies.get(COOKIE)
    if t:
        db.query(AuthSession).filter(AuthSession.id == tok_hash(t)).delete()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@r.post("/logout-all", dependencies=[Depends(csrf)])
def logout_all(response: Response, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    db.query(AuthSession).filter(AuthSession.user_id == u.id).delete()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


class Profile(BaseModel):
    name: str


NAME_LOCK_DAYS = 7


def name_next(u: User) -> int | None:
    """When the account name may be changed next (epoch seconds), or None if it may be changed now."""
    if not u.name_changed:
        return None
    nxt = u.name_changed + NAME_LOCK_DAYS * 86400
    return nxt if nxt > now() else None


@r.post("/profile", dependencies=[Depends(csrf)])
def profile(body: Profile, u: User = Depends(need_user)):
    n = re.sub(r"\s+", " ", body.name).strip()[:80]
    if len(n) >= 2 and n != u.name:
        if u.aadhaar_verified:
            raise HTTPException(423, "Your name is confirmed from Aadhaar through DigiLocker and cannot be edited here. If your Aadhaar name changed, verify again.")
        nxt = name_next(u)
        if nxt:
            raise HTTPException(423, f"Your name (as on Aadhaar) can be changed once a week. Next change: {time.strftime('%d %b', time.localtime(nxt))}.")
        u.name = n
        # completing the health card right after sign-up is not a "change": the weekly rule starts after the first day
        if u.name_changed or now() - (u.created or 0) > 86400:
            u.name_changed = now()
    return me_json(u)


# ---- add or verify an email / mobile on the signed-in account (verified badge) --------------------------------------
class ContactStart(BaseModel):
    value: str
    method: str = "code"


@r.post("/contact/backup", dependencies=[Depends(csrf)])
def backup_start(body: ContactStart, request: Request, db: Session = Depends(get_db, scope="function"), u: User = Depends(need_user)):
    """A second mobile for getting back in (board: account recovery). Proved by a code like any other number."""
    limit(request, "contact", 8, 600)
    kind, target = norm_id(body.value)
    if kind == "phone" and not messaging.phone_codes():
        raise HTTPException(400, "Mobile numbers can't get codes just now, so this one can't be verified yet. Codes come to your email.")
    if kind != "phone" or not target:
        raise HTTPException(400, "Enter a 10-digit mobile number")
    if target == u.phone:
        raise HTTPException(400, "That's the number you sign in with. Add a different one.")
    if db.scalar(select(User.id).where((User.phone_ix == phone_key(target)) | (User.recovery_ix == phone_key(target)), User.id != u.id)):
        raise HTTPException(409, "This mobile number is linked to another account.")
    f = new_flow(db, "contact", 10, user_id=u.id, data={"kind": "phone2", "target": target})
    return {"flow": f.id, "sentTo": masked("phone", target), "channel": "phone", **send_code(request, db, target, "phone", "contact")}


@r.delete("/contact/backup", dependencies=[Depends(csrf)])
def backup_remove(u: User = Depends(need_user)):
    u.recovery_phone = ""
    return me_json(u)


@r.post("/contact/start", dependencies=[Depends(csrf)])
def contact_start(body: ContactStart, request: Request, db: Session = Depends(get_db, scope="function"), u: User = Depends(need_user)):
    limit(request, "contact", 8, 600)
    kind, target = norm_id(body.value)
    if kind == "phone" and not messaging.phone_codes():
        raise HTTPException(400, "Mobile numbers can't get codes just now, so this one can't be verified yet. Codes come to your email.")
    if (kind == "email" and u.email == target and u.email_verified) or (kind == "phone" and u.phone == target and u.phone_verified):
        raise HTTPException(400, "This is already verified on your account.")
    other = db.scalar(select(User.id).where(((User.email_ix == email_key(target)) if kind == "email" else (User.phone_ix == phone_key(target))), User.id != u.id))
    if other:
        raise HTTPException(409, "This " + ("email" if kind == "email" else "mobile number") + " is linked to another account.")
    f = new_flow(db, "contact", 10, user_id=u.id, data={"kind": kind, "target": target})
    out = {"rsms": True} if kind == "phone" and body.method == "rsms" and rsms_ready() else send_code(request, db, target, kind, "contact")
    return {"flow": f.id, "sentTo": masked(kind, target), "channel": kind, **out}


@r.post("/contact/verify", dependencies=[Depends(csrf)])
def contact_verify(body: FlowCode, request: Request, db: Session = Depends(get_db, scope="function"), u: User = Depends(need_user)):
    limit(request, "verify", 20, 600)
    f = get_flow(db, body.flow, "contact")
    if f.user_id != u.id:
        raise HTTPException(400, "This step has expired. Please start again.")
    d = f.data
    verify_code(db, d["target"], "contact", body)
    if d["kind"] == "phone2":
        if db.scalar(select(User.id).where((User.phone_ix == phone_key(d["target"])) | (User.recovery_ix == phone_key(d["target"])), User.id != u.id)):
            raise HTTPException(409, "This is now linked to another account.")
        u.recovery_phone = d["target"]
        db.delete(f)
        return me_json(u)
    match = (User.email_ix == email_key(d["target"])) if d["kind"] == "email" else (User.phone_ix == phone_key(d["target"]))
    if db.scalar(select(User.id).where(match, User.id != u.id)):
        raise HTTPException(409, "This is now linked to another account.")
    old = u.email if d["kind"] == "email" else u.phone
    if d["kind"] == "email":
        u.email, u.email_verified = d["target"], True
    else:
        u.phone, u.phone_verified = d["target"], True
    if old and old != d["target"]:
        from .ops import security
        security(db, "contact:" + d["kind"], u.id, request)
        u.contact_changed, u.contact_changed_kind = now(), d["kind"]
        alert_old_contact(d["kind"], old)
    from .models import ProfileChange
    db.add(ProfileChange(user_id=u.id, fields=("email" if d["kind"] == "email" else "mobile"), device=device_of(request)))
    db.delete(f)
    return me_json(u)


def device_of(request: Request) -> str:
    ua = request.headers.get("user-agent", "")
    os_ = next((n for k, n in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"), ("Mac OS", "Mac"), ("Linux", "Linux")) if k in ua), "Unknown device")
    br = next((n for k, n in (("Edg/", "Edge"), ("Chrome/", "Chrome"), ("Firefox/", "Firefox"), ("Safari/", "Safari")) if k in ua), "browser")
    return f"{br} on {os_}"


def alert_old_contact(kind: str, old: str) -> None:
    """Account-takeover defence: the address being replaced is told, with a way back."""
    msg = ("The " + ("email" if kind == "email" else "mobile number") + " on your Urban Health account was just changed. "
           "Not you? Sign in and reset your password, or write to support@urbanhealth.in to lock the account.")
    try:
        if kind == "email":
            messaging.mail(old, "Your Urban Health email was changed", msg)
        else:
            messaging.send_text_sms(old, "Urban Health: " + msg)
    except Exception:
        pass


def erase_user(db: Session, u: User) -> None:
    """Everything account_delete removes, callable by an admin carrying out a DPDP erasure request."""
    from .models import Household, HouseholdState, Invite
    from .people import delete_user_data
    delete_user_data(db, u)          # per-person profile, records and files; 409 if a dependent would be left alone
    if u.household_id:
        h = db.get(Household, u.household_id)
        if h:  # orders and invoices stay for pharmacy and tax law, without personal details
            h.name, h.phone, h.email, h.lat, h.lng = "", "", "", None, None
        others = db.scalar(select(func.count(User.id)).where(User.household_id == u.household_id, User.id != u.id)) or 0
        if not others:  # last account in the family: the encrypted store and documents go too
            st = db.get(HouseholdState, u.household_id)
            if st:
                db.delete(st)
            db.query(Invite).filter(Invite.household_id == u.household_id).delete()
            from . import storage
            storage.delete_household(db, u.household_id)
        from .models import PushSub
        db.query(PushSub).filter(PushSub.user_id == u.id).delete()
    db.query(AuthSession).filter(AuthSession.user_id == u.id).delete()
    db.query(AuthFlow).filter(AuthFlow.user_id == u.id).delete()
    from .models import Setting
    for k in ("nominee:" + u.id,):   # the nominee's contact details leave with the account
        st_ = db.get(Setting, k)
        if st_:
            db.delete(st_)
    targets = [t for t in (u.email, u.phone) if t]
    if targets:
        db.query(OtpCode).filter(OtpCode.target.in_([otp_target(t) for t in targets] + targets)).delete(synchronize_session=False)
    db.delete(u)


# ---- delete the account (DPDP right to erasure). Health records live on the device and are deleted there. -------
class DeleteAccount(BaseModel):
    confirm: str
    later: bool = False      # the app asks for 48 hours' notice: erased then unless cancelled


ERASE_NOTICE = 48 * 3600


@r.get("/account/delete")
def account_delete_status(db: Session = Depends(get_db, scope="function"), u: User = Depends(need_user)):
    from .models import Setting
    s = db.get(Setting, "erase:" + u.id)
    return {"at": (s.value or {}).get("at") if s else None}


@r.post("/account/delete/cancel", dependencies=[Depends(csrf)])
def account_delete_cancel(db: Session = Depends(get_db, scope="function"), u: User = Depends(need_user)):
    from .models import Setting
    s = db.get(Setting, "erase:" + u.id)
    if s:
        db.delete(s)
        db.commit()
    return {"at": None}


@r.post("/account/delete", dependencies=[Depends(csrf)])
def account_delete(body: DeleteAccount, request: Request, response: Response, db: Session = Depends(get_db, scope="function"), u: User = Depends(need_user)):
    limit(request, "delete", 5, 3600)
    if body.confirm.strip().upper() != "DELETE":
        raise HTTPException(400, 'Type DELETE to confirm.')
    if body.later:
        from .models import Setting
        from .people import _note, guardian_block
        why = guardian_block(db, u)
        if why:
            raise HTTPException(409, why)
        at = now() + ERASE_NOTICE
        s = db.get(Setting, "erase:" + u.id) or Setting(key="erase:" + u.id)
        s.value = {"at": at, "asked": now()}
        db.merge(s)
        when = time.strftime("%d %b, %I:%M %p", time.localtime(at))
        _note(db, u.household_id or "", "family", "Your account will be deleted on " + when,
              "Everything you added goes then. Changed your mind? Open Privacy and tap Keep my account.", to_user=u.id)
        try:
            if u.email:
                messaging.mail(u.email, "Your Urban Health account will be deleted", f"You asked us to delete your Urban Health account. It will be erased on {when}. If this wasn't you, or you changed your mind, open the app and choose Privacy → Keep my account.")
        except Exception:
            pass
        db.commit()
        return {"scheduled": at}
    erase_user(db, u)
    response.delete_cookie(COOKIE, path="/")
    return {"deleted": True}


# ---- Sign in with Google ----------------------------------------------------------------------------------------------
class GoogleIn(BaseModel):
    credential: str
    terms: bool = False


def google_claims(credential: str) -> dict:
    """Check a Google Identity Services ID token with Google and return its claims, or {} when it is not for us."""
    import json
    import urllib.parse
    import urllib.request
    cid = os.getenv("GOOGLE_CLIENT_ID", "")
    if not cid or not credential or len(credential) > 4096:
        return {}
    try:
        # Local check against Google's published keys (cached by google-auth): no network round trip per sign-in.
        from google.auth.transport import requests as g_requests
        from google.oauth2 import id_token as g_id_token
        global _G_REQ
        try:
            _G_REQ
        except NameError:
            _G_REQ = g_requests.Request()
        c = g_id_token.verify_oauth2_token(credential, _G_REQ, cid, clock_skew_in_seconds=10)
        if c.get("iss") in ("accounts.google.com", "https://accounts.google.com") and c.get("email_verified") is True:
            return c
        return {}
    except ImportError:
        pass   # library missing: fall back to tokeninfo below
    except ValueError:
        return {}   # bad signature, wrong audience or expired
    except Exception as e:
        print("[auth] google local verify failed, using tokeninfo:", type(e).__name__, flush=True)
    try:
        with urllib.request.urlopen("https://oauth2.googleapis.com/tokeninfo?" + urllib.parse.urlencode({"id_token": credential}), timeout=8) as r:
            c = json.loads(r.read().decode())
    except Exception:
        return {}
    if c.get("aud") != cid or c.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        return {}
    if str(c.get("email_verified")).lower() != "true" or int(c.get("exp", 0)) < now():
        return {}
    return c


@r.post("/google", dependencies=[Depends(csrf)])
def google_signin(body: GoogleIn, request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    """One tap: an existing account with this Gmail signs in; a new one is created (terms required). Google has already
    verified the address, so it counts as a verified email. A mobile number is asked for during setup."""
    limit(request, "google", 20, 600)
    if not os.getenv("GOOGLE_CLIENT_ID"):
        raise HTTPException(503, "Google sign-in is not set up on this server yet.")
    c = google_claims(body.credential)
    if not c:
        raise HTTPException(400, "Google could not confirm this account. Try again.")
    email = c["email"].strip().lower()
    u = db.scalar(select(User).where(User.email_ix == email_key(email)))
    new = False
    if u:
        if u.disabled:
            raise HTTPException(403, "This account is disabled. Contact support.")
        u.email_verified = True
    else:
        if not body.terms:
            raise HTTPException(400, "Please agree to the Terms and Privacy Policy to create your account.")
        u = User(name=(c.get("name") or email.split("@")[0])[:80], email=email, email_verified=True)
        db.add(u)
        db.flush()
        record_consent(db, request, u, "google")
        new = True
    out = start_session(request, response, db, u, "google")
    return {**out, "new": new}


# ---- reverse SMS ------------------------------------------------------------------------------------------------------
# Instead of us texting a code, the person texts us. Their Messages app opens with our number and a one-use phrase
# (UH-4F7K2Q) already filled in; they tap Send. The SMS provider (or, for testing, a phone forwarding its texts) posts
# the text to /rsms/inbound with a shared secret. A text proves the number when its phrase matches a live attempt AND it
# came from the number the person typed. The verify endpoints above then accept {rsms: id} in place of a code, once.
#   REVERSE_SMS_NUMBER  the number people text (E.164, e.g. +919876543210)
#   REVERSE_SMS_SECRET  shared secret the forwarder sends, in the X-UH-Key header only (POST)
#   REVERSE_SMS_SOURCE  provider | forwarder. The proof is only as good as the sender number we are told. A real SMS
#                       provider reports it from the network; a forwarding phone's app can claim any sender, so
#                       "forwarder" is for testing and is refused when APP_ENV=production.
RSMS_ALPHA = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I/L
RSMS_RE = re.compile(r"\bUH-([A-Z2-9]{6})\b", re.I)


def rsms_number() -> str:
    n = re.sub(r"[\s()-]", "", os.getenv("REVERSE_SMS_NUMBER", ""))
    if re.fullmatch(r"[6-9]\d{9}", n):
        n = "+91" + n
    return n if re.fullmatch(r"\+\d{10,15}", n) else ""


def rsms_ready() -> bool:
    if not messaging.phone_codes():
        return False
    if os.getenv("REVERSE_SMS_SOURCE", "provider") == "forwarder" and os.getenv("APP_ENV", "production") == "production":
        return False
    return bool(rsms_number() and os.getenv("REVERSE_SMS_SECRET", ""))


def _rsms_hash(tok: str) -> str:
    return hashlib.sha256(("rsms:" + tok.upper() + ":" + SECRET).encode()).hexdigest()


_PARENT = {"otp": ("otp", None), "signup": ("signup", "signup"), "contact": ("contact", "contact")}


class RsmsStart(BaseModel):
    flow: str
    kind: str   # otp | signup | contact: the step this text proves the number for


@r.post("/rsms/start", dependencies=[Depends(csrf)])
def rsms_start(body: RsmsStart, request: Request, db: Session = Depends(get_db, scope="function")):
    limit(request, "rsms", 12, 600)
    if body.kind not in _PARENT:
        raise HTTPException(400, "This step has expired. Please start again.")
    if not rsms_ready():
        raise HTTPException(503, "Verifying by text is not set up yet. Get a code instead.")
    pf = get_flow(db, body.flow, _PARENT[body.kind][0])
    d = pf.data or {}
    if d.get("kind") != "phone":
        raise HTTPException(400, "Texts can only verify a mobile number.")
    purpose = d.get("purpose") or _PARENT[body.kind][1]
    # one live text per step: a new one replaces the old
    for old in db.scalars(select(AuthFlow).where(AuthFlow.kind == "rsms")):
        if (old.data or {}).get("parent") == pf.id:
            db.delete(old)
    tok = "".join(secrets.choice(RSMS_ALPHA) for _ in range(6))
    f = new_flow(db, "rsms", 10, challenge=_rsms_hash(tok), user_id=pf.user_id or "",
                 data={"parent": pf.id, "target": d["target"], "purpose": purpose, "state": "pending"})
    to = rsms_number()
    text = f"Urban Health sign-in UH-{tok}. Sending this text confirms this number is mine."
    from urllib.parse import quote
    uri = f"sms:{to}?&body={quote(text)}"
    f.data = {**f.data, "uri": uri}
    return {"id": f.id, "to": to, "toShown": to[:3] + " " + to[3:8] + " " + to[8:], "text": text, "phrase": "UH-" + tok,
            "uri": uri, "expires": 600}


@r.get("/rsms/status")
def rsms_status(id: str, request: Request, db: Session = Depends(get_db, scope="function")):
    limit(request, "rsmsstat", 400, 600)
    f = db.get(AuthFlow, id or "")
    if not f or f.kind != "rsms":
        return {"state": "gone"}
    if f.expires < now():
        return {"state": "expired"}
    d = f.data or {}
    return {"state": d.get("state", "pending"), **({"from": d["fromShown"]} if d.get("fromShown") else {})}


@r.get("/rsms/qr.svg")
def rsms_qr(id: str, db: Session = Depends(get_db, scope="function")):
    """For a computer: a QR the phone scans to open the same ready-made text."""
    import io
    import qrcode
    import qrcode.image.svg
    f = db.get(AuthFlow, id or "")
    if not f or f.kind != "rsms" or f.expires < now() or not (f.data or {}).get("uri"):
        raise HTTPException(404, "This text has expired. Start again.")
    img = qrcode.make(f.data["uri"], image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=1)
    b = io.BytesIO()
    img.save(b)
    return Response(b.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


async def _inbound_fields(request: Request) -> tuple[str, str, str]:
    q = request.query_params
    data: dict = {}
    ct = request.headers.get("content-type", "")
    try:
        if "json" in ct:
            data = await request.json()
        elif "form" in ct:
            data = dict(await request.form())
        else:
            raw = (await request.body()).decode("utf-8", "ignore")
            data = json.loads(raw) if raw.strip().startswith("{") else {"text": raw}
    except Exception:
        data = {}
    pick = lambda *ks: next((str(data.get(k) or q.get(k) or "") for k in ks if (data.get(k) or q.get(k))), "")
    key = request.headers.get("x-uh-key", "")   # header only: a secret in a URL ends up in every proxy and provider log
    return key, pick("from", "sender", "msisdn", "mobile", "From", "number"), pick("text", "message", "body", "content", "Body", "msg")


@r.post("/rsms/inbound")
async def rsms_inbound(request: Request, db: Session = Depends(get_db, scope="function")):
    """Called by the SMS provider (or a forwarding phone) for every text that reaches REVERSE_SMS_NUMBER."""
    limit(request, "rsmsin", 600, 600)
    key, sender, text = await _inbound_fields(request)
    secret = os.getenv("REVERSE_SMS_SECRET", "") if rsms_ready() else ""
    if not secret or not hmac.compare_digest(key.encode(), secret.encode()):
        raise HTTPException(401, "Not allowed")
    m = RSMS_RE.search(text or "")
    if not m:
        return {"ok": False, "why": "no phrase"}
    f = db.scalar(select(AuthFlow).where(AuthFlow.kind == "rsms", AuthFlow.challenge == _rsms_hash(m.group(1))))
    if not f or f.expires < now() or (f.data or {}).get("state") == "ok":
        return {"ok": False, "why": "unknown or expired"}
    try:
        _, frm = norm_id(re.sub(r"[^\d+]", "", sender))
    except HTTPException:
        frm = ""
    d = dict(f.data or {})
    if frm and frm == d.get("target"):
        d["state"] = "ok"
    else:
        d["state"], d["fromShown"] = "mismatch", (masked("phone", frm) if frm else "an unknown number")
    f.data = d
    return {"ok": d["state"] == "ok"}


class CodeSend(BaseModel):
    flow: str
    kind: str   # otp | signup | contact
    to: str = ""   # "email": a mobile sign-in code goes to the account's email instead (WhatsApp did not arrive)


@r.post("/code/send", dependencies=[Depends(csrf)])
def code_send(body: CodeSend, request: Request, db: Session = Depends(get_db, scope="function")):
    """Send (or resend) the 6-digit code for a step already started: "Resend code" and "Get a code instead"."""
    limit(request, "otp", 10, 600)
    if body.kind not in _PARENT:
        raise HTTPException(400, "This step has expired. Please start again.")
    pf = get_flow(db, body.flow, _PARENT[body.kind][0])
    d = pf.data or {}
    purpose = d.get("purpose") or _PARENT[body.kind][1]
    if body.kind == "otp" and d.get("new"):
        purpose = "signup"   # a new number or email is verified against "signup" (otp_verify), so a resent code must be too
    if body.kind == "otp" and d.get("via") == "phone":   # a mobile number whose code goes to the account's email
        if pf.user_id and d.get("target"):
            send_code(request, db, d["target"], "email", purpose)
        return {"sentTo": "the email on this account", "channel": "email", "viaEmail": True}
    if body.kind == "otp" and not pf.user_id and not d.get("new"):
        return {"sentTo": masked(d["kind"], d["target"]), "channel": d["kind"]}   # same answer whether or not the account exists
    if body.to == "email" and d.get("kind") == "phone":
        u = db.get(User, pf.user_id) if pf.user_id else None
        mail = (u.email or "") if u and not u.disabled else ""
        if not mail:
            raise HTTPException(400, "There is no email on this account. Sign in with your email, or try WhatsApp again." if pf.user_id else
                                "A new account by mobile needs the WhatsApp code. Or create your account with your email instead.")
        out = send_code(request, db, d["target"], "phone", purpose, email_to=mail)
        return {"sentTo": masked("email", mail), "channel": "phone", "viaEmail": True, **{k: v for k, v in out.items() if k == "demo"}}
    out = send_code(request, db, d["target"], d["kind"], purpose)
    return {"sentTo": masked(d["kind"], d["target"]), "channel": d["kind"], **out}
