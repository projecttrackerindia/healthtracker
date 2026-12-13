"""Government health cover: which schemes a family member may qualify for, and how to apply.

There is no public API that lets a private app enrol anyone in PM-JAY or a state scheme: enrolment happens on the
government's own portal, the Ayushman app, a Common Service Centre or an empanelled hospital, with Aadhaar e-KYC.
So this module does the honest part: it asks a few questions, says which schemes look likely and why, lists the
documents, links to the official page and helpline, and lets the family keep the card number in the app.

Rules change. Every scheme carries the date its details were last checked, and the app says "the portal decides".
"""
from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import SchemeCard, now

r = APIRouter(prefix="/api/v2/schemes")
CHECKED = "Nov 2026"

# kind: central | state | job.  rule: function name below.  States use the names the app already stores.
SCHEMES: dict[str, dict] = {
    "pmjay": {"name": "Ayushman Bharat PM-JAY", "kind": "central", "cover": "₹5 lakh a family a year",
              "who": "Families in the SECC 2011 list or the state's added list (many ration-card families are added).",
              "apply": "Check your name at beneficiary.nha.gov.in or the Ayushman app with Aadhaar, then do e-KYC. A Common Service Centre or an empanelled hospital's Arogya Mitra can do it for you.",
              "url": "https://beneficiary.nha.gov.in", "help": "14555",
              "docs": ["Aadhaar (with your mobile linked)", "Ration card", "Mobile phone for the OTP"]},
    "vayvandana": {"name": "Ayushman Vay Vandana (70+)", "kind": "central", "cover": "₹5 lakh a year for the senior, on top of family cover",
                   "who": "Everyone aged 70 or more, whatever the income.",
                   "apply": "Register on the Ayushman app or beneficiary.nha.gov.in with Aadhaar e-KYC. Takes about 10 minutes.",
                   "url": "https://beneficiary.nha.gov.in", "help": "14555",
                   "docs": ["Aadhaar showing age 70+", "Mobile phone for the OTP"]},
    "cghs": {"name": "CGHS", "kind": "job", "cover": "Treatment at CGHS centres and listed hospitals",
             "who": "Central government employees, pensioners and their dependants.",
             "apply": "Apply through your office (serving) or online on the CGHS portal (pensioners).",
             "url": "https://cghs.mohfw.gov.in", "help": "1800-208-8900", "docs": ["Service or PPO details", "Dependants' proof", "Photos"]},
    "echs": {"name": "ECHS", "kind": "job", "cover": "Treatment at ECHS polyclinics and listed hospitals",
             "who": "Ex-servicemen drawing a pension, and their dependants.",
             "apply": "Apply online on the ECHS portal or at your station headquarters.",
             "url": "https://echs.gov.in", "help": "1800-114-115", "docs": ["Discharge book / PPO", "Dependants' proof"]},
    "esic": {"name": "ESIC", "kind": "job", "cover": "Free treatment at ESI dispensaries and hospitals",
             "who": "Workers registered by their employer under ESI (usually earning up to ₹21,000 a month) and family.",
             "apply": "Your employer registers you. Download your e-Pehchan card from the ESIC portal.",
             "url": "https://www.esic.gov.in", "help": "1800-11-2526", "docs": ["Insurance number from your employer", "Aadhaar"]},
    # State schemes. Most now run together with PM-JAY: one card, higher cover.
    "aarogyasri": {"name": "Rajiv Aarogyasri", "kind": "state", "state": "Telangana", "cover": "Up to ₹10 lakh a family a year",
                   "who": "Families with a white ration card (food security card) in Telangana.", "card": True,
                   "apply": "Show the ration card and Aadhaar at an empanelled hospital's Aarogyamithra desk; no separate enrolment.",
                   "url": "https://aarogyasri.telangana.gov.in", "help": "104", "docs": ["White ration card", "Aadhaar"]},
    "ntrvs": {"name": "Dr NTR Vaidya Seva", "kind": "state", "state": "Andhra Pradesh", "cover": "Cashless treatment, family floater",
              "who": "Families with a rice card in Andhra Pradesh.", "card": True,
              "apply": "Show the rice card and Aadhaar at an empanelled hospital; Vaidya Mitra registers you.",
              "url": "https://drntrvaidyaseva.ap.gov.in", "help": "104", "docs": ["Rice card", "Aadhaar"]},
    "cmchis": {"name": "CM Comprehensive Health Insurance (CMCHIS)", "kind": "state", "state": "Tamil Nadu", "cover": "Up to ₹5 lakh a family a year",
               "who": "Tamil Nadu families with a yearly income up to ₹1.2 lakh.", "card": True,
               "apply": "Get an income certificate, then enrol at the district CMCHIS kiosk with the ration card.",
               "url": "https://www.cmchistn.com", "help": "1800-425-3993", "docs": ["Ration card", "Income certificate", "Aadhaar"]},
    "mjpjay": {"name": "Mahatma Jyotirao Phule Jan Arogya Yojana", "kind": "state", "state": "Maharashtra", "cover": "Up to ₹5 lakh a family a year",
               "who": "Maharashtra families with a yellow, orange, white or Antyodaya ration card.", "card": True,
               "apply": "Show the ration card and Aadhaar at an empanelled hospital's Arogyamitra desk.",
               "url": "https://www.jeevandayee.gov.in", "help": "155388", "docs": ["Ration card", "Aadhaar"]},
    "abark": {"name": "Ayushman Bharat – Arogya Karnataka", "kind": "state", "state": "Karnataka", "cover": "₹5 lakh for BPL families; co-pay for others",
              "who": "Karnataka residents; full cover with a BPL (priority household) card.", "card": True,
              "apply": "Get the AB-ArK card at a Karnataka One centre or an empanelled hospital with Aadhaar and ration card.",
              "url": "https://arogya.karnataka.gov.in", "help": "104", "docs": ["Ration card", "Aadhaar"]},
    "kasp": {"name": "Karunya Arogya Suraksha Padhathi (KASP)", "kind": "state", "state": "Kerala", "cover": "₹5 lakh a family a year",
             "who": "Kerala families in the PM-JAY list or earlier RSBY/state lists.", "card": True,
             "apply": "Check eligibility at an empanelled hospital's KASP desk with the ration card and Aadhaar.",
             "url": "https://sha.kerala.gov.in", "help": "14555", "docs": ["Ration card", "Aadhaar"]},
    "bsky": {"name": "Biju Swasthya Kalyan Yojana", "kind": "state", "state": "Odisha", "cover": "₹5 lakh a family (₹10 lakh for women)",
             "who": "Odisha families with a food security (NFSA/SFSS) card.", "card": True,
             "apply": "Use the BSKY card, or the ration card and Aadhaar, at an empanelled hospital.",
             "url": "https://bsky.odisha.gov.in", "help": "104", "docs": ["Ration card", "Aadhaar"]},
    "swasthyasathi": {"name": "Swasthya Sathi", "kind": "state", "state": "West Bengal", "cover": "₹5 lakh a family a year",
                      "who": "West Bengal residents not covered by another government scheme.",
                      "apply": "Apply at a Duare Sarkar camp or on the Swasthya Sathi portal.",
                      "url": "https://swasthyasathi.gov.in", "help": "1800-345-5384", "docs": ["Aadhaar", "Proof of residence in West Bengal"]},
}
STATES = sorted({s["state"] for s in SCHEMES.values() if s.get("state")} | {"Delhi", "Gujarat", "Rajasthan", "Uttar Pradesh", "Bihar", "Madhya Pradesh", "Punjab", "Haryana", "Assam", "Other"})


class CheckIn(BaseModel):
    state: str = ""
    age: int | None = None
    rationCard: str = ""        # "yes" | "no" | "dontknow"
    job: str = ""               # "central" | "exservice" | "esi" | "" (none)
    incomeLow: bool | None = None   # yearly family income under about ₹1.2–2.5 lakh



def _seal(obj) -> str:
    """The card column is TEXT, so the sealed bytes go in as base64 — raw bytes don't survive Postgres."""
    import base64
    from .family import encrypt
    return "b64:" + base64.b64encode(encrypt(obj)).decode()


def _open(v):
    """Read a card number back: base64 (new), raw bytes, or the hex/str forms older rows were left in."""
    import base64
    from .family import decrypt
    if not v:
        return None
    try:
        if isinstance(v, (bytes, bytearray, memoryview)):
            return decrypt(bytes(v))
        if v.startswith("b64:"):
            return decrypt(base64.b64decode(v[4:]))
        if v.startswith("\\x"):
            return decrypt(bytes.fromhex(v[2:]))
        return decrypt(v.encode("latin-1", "ignore"))
    except Exception:
        return None


def _public(k: str) -> dict:
    s = SCHEMES[k]
    return {"id": k, **{x: s.get(x) for x in ("name", "kind", "state", "cover", "who", "apply", "url", "help", "docs")}}


def check(b: CheckIn) -> list[dict]:
    """Likely / maybe for each scheme, with the reason in a sentence. Never "no" — the portal decides."""
    out: list[dict] = []
    card = b.rationCard == "yes"

    def add(k, level, why):
        out.append({**_public(k), "level": level, "why": why})

    if b.age is not None and b.age >= 70:
        add("vayvandana", "likely", "Everyone 70 or older qualifies, whatever the income.")
    if b.job == "central":
        add("cghs", "likely", "Central government staff and pensioners are covered by CGHS.")
    if b.job == "exservice":
        add("echs", "likely", "Pensioned ex-servicemen are covered by ECHS.")
    if b.job == "esi":
        add("esic", "likely", "Workers registered under ESI are covered with their family.")
    if b.job in ("central", "exservice"):
        out.append({"id": "note", "level": "note", "name": "One scheme only",
                    "why": "With CGHS or ECHS you must choose: you can't use PM-JAY as well. The 70+ cover lets you pick either."})
    else:
        st = next((k for k, s in SCHEMES.items() if s.get("state") == b.state), None)
        if st:
            sc = SCHEMES[st]
            if b.state == "West Bengal":
                add(st, "likely", "Open to West Bengal residents without another government scheme.")
            elif sc.get("card") and card:
                add(st, "likely", f"You said you have a ration card; {sc['state']} covers card-holding families.")
            elif b.state == "Tamil Nadu" and b.incomeLow:
                add(st, "likely", "Family income under ₹1.2 lakh a year qualifies.")
            else:
                add(st, "maybe", "Depends on your ration card or income. The hospital desk or portal can confirm in minutes.")
        if card or b.incomeLow:
            add("pmjay", "likely" if card and b.incomeLow else "maybe", "Ration-card and low-income families are often on the list. Check with Aadhaar — it takes a minute.")
        else:
            add("pmjay", "maybe", "Only families on the government list qualify. Checking with Aadhaar takes a minute and costs nothing.")
    order = {"likely": 0, "maybe": 1, "note": 2}
    out.sort(key=lambda x: order.get(x["level"], 3))
    return out


@r.get("")
def catalogue():
    return {"checked": CHECKED, "states": STATES, "schemes": [_public(k) for k in SCHEMES],
            "note": "We can't enrol you ourselves — no government system allows apps to do that. We show where and how, and keep your card here."}


@r.post("/check")
def run_check(b: CheckIn):
    if b.age is not None and not 0 <= b.age <= 120:
        raise HTTPException(400, "Enter an age between 0 and 120.")
    return {"checked": CHECKED, "results": check(b),
            "beware": "Enrolment is always free. Nobody from the government will ask for money or an OTP on a call."}


# ---- cards the family keeps ---------------------------------------------------------------------------------------
def _user(request: Request, db: Session):
    from .auth import current_user
    u = current_user(request, db)
    if not u or not u.household_id:
        raise HTTPException(401, "Sign in first")
    return u


class CardIn(BaseModel):
    scheme: str                     # a scheme id, or "private" | "employer"
    number: str
    memberId: str = ""
    members: list[str] = []
    validUntil: str = ""
    insurer: str = ""
    plan: str = ""
    sumInsured: int = 0
    helpline: str = ""
    helpline2: str = ""
    validFrom: str = ""


KINDS = {"private": "Health insurance", "employer": "Employer cover"}


def _card(c: SchemeCard, full: bool = False) -> dict:
    from .family import decrypt
    sc = SCHEMES.get(c.scheme, {})
    d = {"id": c.id, "scheme": c.scheme, "name": c.insurer or sc.get("name") or KINDS.get(c.scheme, c.scheme), "plan": c.plan or sc.get("cover", ""),
         "memberId": c.member_id, "members": c.members or ([c.member_id] if c.member_id else []), "last4": c.last4, "validUntil": c.valid_until,
         "help": c.helpline or sc.get("help", ""), "help2": getattr(c, "helpline2", "") or "", "sumInsured": c.sum_insured, "kind": "gov" if c.scheme in SCHEMES else c.scheme,
         "files": sorted((c.files or {}).keys()), "terms": c.terms or {}, "claims": c.claims or []}
    d.update(_usage(c))
    d.update(cover_status(c.valid_until, (c.terms or {}).get("valid_from") or ""))
    if full:
        try:
            d["number"] = (_open(c.blob) or {}).get("n", "")
            if d["number"]:
                from . import totp
                d["qr"] = totp.qr_svg(d["number"])   # the desk scans this instead of typing
        except Exception as e:   # the desk needs this number; say why it is missing instead of showing a blank
            print(f"[cards] number unreadable for card {c.id}: {type(e).__name__}", flush=True)
            d["number"] = ""
    return d


@r.get("/cards")
def cards(request: Request, db: Session = Depends(get_db, scope="function")):
    u = _user(request, db)
    rows = db.scalars(select(SchemeCard).where(SchemeCard.household_id == u.household_id).order_by(SchemeCard.created.desc())).all()
    return {"rows": [_card(c) for c in rows]}


def _fill(c: SchemeCard, b: CardIn) -> None:
    from .family import encrypt
    if b.scheme not in SCHEMES and b.scheme not in KINDS:
        raise HTTPException(400, "Choose the type of cover.")
    n = re.sub(r"[^A-Za-z0-9/\-]", "", b.number).upper()
    if not 4 <= len(n) <= 40:
        raise HTTPException(400, "Enter the card or policy number as printed.")
    if re.fullmatch(r"\d{12}", re.sub(r"\D", "", n)) and len(re.sub(r"\D", "", n)) == len(n):
        raise HTTPException(400, "That looks like an Aadhaar number. Enter the card or policy number instead — we don't store Aadhaar.")
    if b.validUntil and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", b.validUntil):
        raise HTTPException(400, "Valid-until must be a date.")
    import datetime as _dt
    for v in (b.validUntil, b.validFrom):
        if v and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            try:
                y = _dt.date.fromisoformat(v).year
            except ValueError:
                raise HTTPException(400, "That date does not exist. Check the day and month.")
            if not 1990 <= y <= _dt.date.today().year + 30:
                raise HTTPException(400, "Check the year on the card.")
    if b.validFrom and b.validUntil and re.fullmatch(r"\d{4}-\d{2}-\d{2}", b.validFrom) and b.validFrom > b.validUntil:
        raise HTTPException(400, "The policy's start date is after its end date. Check both dates on the card.")
    if b.scheme in SCHEMES and b.sumInsured and b.sumInsured > 2_500_000:
        raise HTTPException(400, "Government schemes cover up to ₹25 lakh. Check the amount, or choose private insurance.")
    if b.scheme in KINDS and len(b.insurer.strip()) < 2:
        raise HTTPException(400, "Enter the insurer's name.")
    def _one(x: str) -> str:
        return re.sub(r"(?!^\+)[^\d]", "", x.strip())[:20]
    # one number per field; a pasted "1800… / +91…" pair is split into the two fields instead of glued together
    parts = [q for q in re.split(r"[/,;]|\s{2,}|(?<=\d)\s*(?=\+)", b.helpline) if re.sub(r"\D", "", q)]
    hl = _one(parts[0]) if parts else ""
    hl2 = _one(b.helpline2) if b.helpline2.strip() else (_one(parts[1]) if len(parts) > 1 else "")
    c.scheme, c.blob, c.last4, c.valid_until = b.scheme, _seal({"n": n}), re.sub(r"[^A-Z0-9]", "", n)[-4:], b.validUntil
    c.member_id = (b.members[0] if b.members else b.memberId)[:32]
    c.members = [m[:32] for m in b.members[:12]] or None
    c.insurer, c.plan, c.helpline, c.helpline2 = b.insurer.strip()[:80], b.plan.strip()[:80], hl, hl2
    c.sum_insured = max(0, min(100_000_000, int(b.sumInsured or 0)))
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", b.validFrom or ""):   # from the card or the insurer app: waiting periods count from here
        c.terms = {**(c.terms or {}), "valid_from": b.validFrom}


def _own_members(db: Session, hid: str, b: CardIn) -> None:
    """Only this family's people can be on its card: an id from another household is dropped, never stored."""
    from .models import Person
    want = [m for m in ([*b.members] or ([b.memberId] if b.memberId else [])) if m]
    if not want:
        return
    mine = set(db.scalars(select(Person.id).where(Person.household_id == hid, Person.id.in_(want))).all())
    b.members = [m for m in b.members if m in mine]
    if b.memberId and b.memberId not in mine:
        b.memberId = ""


@r.post("/cards")
def add_card(b: CardIn, request: Request, db: Session = Depends(get_db, scope="function")):
    u = _user(request, db)
    _own_members(db, u.household_id, b)
    if len(db.scalars(select(SchemeCard.id).where(SchemeCard.household_id == u.household_id)).all()) >= 20:
        raise HTTPException(400, "Up to 20 cards.")
    c = SchemeCard(household_id=u.household_id)
    _fill(c, b)
    # the same card added again (a second scan, a double tap) updates the one already saved instead of making a copy
    for o in db.scalars(select(SchemeCard).where(SchemeCard.household_id == u.household_id, SchemeCard.scheme == c.scheme,
                                                SchemeCard.last4 == c.last4, SchemeCard.member_id == c.member_id)).all():
        if (o.insurer or "").strip().lower() == (c.insurer or "").strip().lower():
            for f in ("valid_until", "plan", "helpline", "helpline2", "members"):
                if not getattr(o, f) and getattr(c, f):
                    setattr(o, f, getattr(c, f))
            if not o.sum_insured and c.sum_insured:
                o.sum_insured = c.sum_insured
            if c.terms and c.terms.get("valid_from") and not (o.terms or {}).get("valid_from"):
                o.terms = {**(o.terms or {}), "valid_from": c.terms["valid_from"]}
            db.flush()
            return _card(o)
    db.add(c)
    db.flush()
    return _card(c)


TERM_KEYS = ("room_rent", "icu_limit", "copay", "deductible", "waiting_initial_days", "waiting_specific_months", "waiting_ped_months", "maternity",
             "daycare", "pre_post_hospitalisation", "ambulance", "restoration", "no_claim_bonus", "exclusions", "network_url", "tpa", "tpa_phone",
             "cashless_steps", "plain_summary", "valid_from", "policy_type")
CLAIM_STEPS = ("submitted", "preauth", "approved", "settled")


def cover_status(until: str, frm: str = "", today: str | None = None) -> dict:
    """active · expiring (30 days or less) · expired · not_started · unknown (no date on the card). Shown on the card
    and checked before a cashless suggestion, so nobody walks into a hospital on a lapsed policy."""
    import datetime as _dt
    t = _dt.date.fromisoformat(today) if today else _dt.date.today()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", frm or "") and _dt.date.fromisoformat(frm) > t:
        return {"status": "not_started", "daysLeft": None, "statusText": f"Cover starts {frm}"}
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", until or ""):
        return {"status": "unknown", "daysLeft": None, "statusText": "Add the valid-till date from the card"}
    left = (_dt.date.fromisoformat(until) - t).days
    if left < 0:
        return {"status": "expired", "daysLeft": left, "statusText": f"Expired {-left} day{'s' if left != -1 else ''} ago · renew before using it"}
    if left <= 30:
        return {"status": "expiring", "daysLeft": left, "statusText": f"Renews in {left} day{'s' if left != 1 else ''}"}
    return {"status": "active", "daysLeft": left, "statusText": "Active"}


def _usage(c: SchemeCard) -> dict:
    """Cover used this policy year: approved or settled claims since the policy year began (valid_from, else 12 months)."""
    import datetime as _dt
    start = (c.terms or {}).get("valid_from") or ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", start):
        start = (_dt.date.today() - _dt.timedelta(days=365)).isoformat()
    used = sum(int(x.get("approved") or 0) for x in (c.claims or []) if x.get("status") in ("approved", "settled") and (x.get("date") or "") >= start)
    return {"used": used, "left": max(0, c.sum_insured - used) if c.sum_insured else None}


def _mine(request: Request, db: Session, cid: str) -> SchemeCard:
    u = _user(request, db)
    c = db.get(SchemeCard, cid)
    if not c or c.household_id != u.household_id:
        raise HTTPException(404)
    return c


@r.post("/cards/{cid}/read-policy")
def read_policy(cid: str, request: Request, db: Session = Depends(get_db, scope="function")):
    """Read the policy PDF saved with the card and keep the terms that matter at a hospital desk, in plain words."""
    from . import ai, storage
    from .auth import limit
    limit(request, "policy-read", 6, 3600)
    c = _mine(request, db, cid)
    fid = (c.files or {}).get("doc")
    if not fid:
        raise HTTPException(400, "Add the policy PDF first.")
    got = storage.get(db, c.household_id, fid)
    if not got:
        raise HTTPException(404, "The policy file is missing. Add it again.")
    row, data = got
    out = ai.analyze_policy(data, getattr(row, "mime", "") or "application/pdf", "")
    if not out.get("readable", True) and not out.get("room_rent"):
        raise HTTPException(422, (out.get("warnings") or ["We couldn't read this document. Enter the key terms yourself."])[0])
    c.terms = {**(c.terms or {}), **{k: out[k] for k in TERM_KEYS if out.get(k) not in (None, "", [])}, "read": now()}
    if not c.sum_insured and out.get("sum_insured"):
        c.sum_insured = int(out["sum_insured"])
    if not c.valid_until and re.fullmatch(r"\d{4}-\d{2}-\d{2}", out.get("valid_to") or ""):
        c.valid_until = out["valid_to"]
    if not c.helpline and (out.get("tpa_phone") or out.get("claim_helpline")):
        c.helpline = re.sub(r"[^\d+]", "", out.get("tpa_phone") or out.get("claim_helpline"))[:20]
    if not c.plan and out.get("plan_name"):
        c.plan = str(out["plan_name"])[:80]
    return _card(c)


class TermsIn(BaseModel):
    room_rent: str = ""
    copay: str = ""
    waiting_ped_months: int | None = None
    no_claim_bonus: str = ""
    valid_from: str = ""


@r.put("/cards/{cid}/terms")
def set_terms(cid: str, b: TermsIn, request: Request, db: Session = Depends(get_db, scope="function")):
    c = _mine(request, db, cid)
    if b.valid_from and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", b.valid_from):
        raise HTTPException(400, "Policy start must be a date.")
    c.terms = {**(c.terms or {}), **{k: (v.strip()[:120] if isinstance(v, str) else v) for k, v in b.model_dump().items() if v not in (None, "")}}
    return _card(c)


class ClaimIn(BaseModel):
    person: str = ""
    hospital: str = ""
    amount: int = 0
    approved: int = 0
    date: str = ""
    kind: str = "cashless"          # cashless | reimbursement
    status: str = "submitted"       # submitted | preauth | approved | settled | rejected
    note: str = ""


def _claim(b: ClaimIn, old: dict | None = None) -> dict:
    import datetime as _dt
    if b.status not in CLAIM_STEPS + ("rejected",):
        raise HTTPException(400, "Unknown claim status.")
    if b.date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", b.date):
        raise HTTPException(400, "Claim date must be a date.")
    x = {**(old or {}), "person": b.person[:32], "hospital": b.hospital.strip()[:80], "amount": max(0, min(10**8, b.amount)), "approved": max(0, min(10**8, b.approved)),
         "date": b.date or (old or {}).get("date") or _dt.date.today().isoformat(), "kind": "reimbursement" if b.kind == "reimbursement" else "cashless",
         "status": b.status, "note": b.note.strip()[:200]}
    hist = list((old or {}).get("steps") or [])
    if not hist or hist[-1].get("s") != b.status:
        hist.append({"s": b.status, "t": now()})
    x["steps"] = hist[-10:]
    return x


@r.post("/cards/{cid}/claims")
def add_claim(cid: str, b: ClaimIn, request: Request, db: Session = Depends(get_db, scope="function")):
    c = _mine(request, db, cid)
    if len(c.claims or []) >= 50:
        raise HTTPException(400, "Up to 50 claims per card.")
    if len(b.hospital.strip()) < 2:
        raise HTTPException(400, "Enter the hospital's name.")
    x = {"id": uuid.uuid4().hex[:10], **_claim(b)}
    c.claims = [*(c.claims or []), x]
    return _card(c)


@r.put("/cards/{cid}/claims/{clid}")
def edit_claim(cid: str, clid: str, b: ClaimIn, request: Request, db: Session = Depends(get_db, scope="function")):
    c = _mine(request, db, cid)
    rows = list(c.claims or [])
    i = next((n for n, x in enumerate(rows) if x.get("id") == clid), None)
    if i is None:
        raise HTTPException(404)
    rows[i] = _claim(b, rows[i])
    c.claims = rows
    return _card(c)


@r.delete("/cards/{cid}/claims/{clid}")
def del_claim(cid: str, clid: str, request: Request, db: Session = Depends(get_db, scope="function")):
    c = _mine(request, db, cid)
    c.claims = [x for x in (c.claims or []) if x.get("id") != clid]
    return _card(c)


@r.put("/cards/{cid}")
def edit_card(cid: str, b: CardIn, request: Request, db: Session = Depends(get_db, scope="function")):
    u = _user(request, db)
    c = db.get(SchemeCard, cid)
    if not c or c.household_id != u.household_id:
        raise HTTPException(404)
    _own_members(db, u.household_id, b)
    _fill(c, b)
    return _card(c)


SLOTS = {"front": "Card front", "back": "Card back", "doc": "Policy document"}


@r.post("/cards/{cid}/file/{slot}")
async def card_file(cid: str, slot: str, request: Request, db: Session = Depends(get_db, scope="function")):
    """A photo of the card or the policy PDF, stored encrypted like reports."""
    from . import storage
    u = _user(request, db)
    c = db.get(SchemeCard, cid)
    if not c or c.household_id != u.household_id or slot not in SLOTS:
        raise HTTPException(404)
    form = await request.form()
    f = form.get("file")
    if f is None or not hasattr(f, "read"):
        raise HTTPException(400, "Choose a photo or PDF.")
    data = await f.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "Up to 10 MB.")
    mime = (getattr(f, "content_type", "") or "").lower()
    if not (data[:4] == b"%PDF" or data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or data[4:12] in (b"ftypheic", b"ftypmif1", b"ftypheix") or data[8:12] == b"WEBP"):
        raise HTTPException(415, "Use a photo (JPG, PNG, HEIC) or a PDF.")
    real, _ = storage.checked(data, SLOTS[slot])      # the bytes decide the type, never the browser's label
    data = storage.safe_document(data, real)           # no scripts in a PDF, no GPS in a photo
    if real not in ("application/pdf", "image/heic"):
        real = "image/jpeg"
    storage.virus_scan(data)
    fid = f"ins_{c.id}_{slot}"
    storage.put(db, u.household_id, fid, data, real, SLOTS[slot], u.id)
    c.files = {**(c.files or {}), slot: fid}
    return _card(c)


@r.get("/cards/{cid}/file/{slot}")
def card_file_get(cid: str, slot: str, request: Request, db: Session = Depends(get_db, scope="function")):
    from fastapi.responses import Response
    from . import storage
    u = _user(request, db)
    c = db.get(SchemeCard, cid)
    if not c or c.household_id != u.household_id or slot not in (c.files or {}):
        raise HTTPException(404)
    got = storage.get(db, u.household_id, c.files[slot])
    if not got:
        raise HTTPException(404)
    row, data = got
    mime = getattr(row, "mime", "") or "application/octet-stream"
    return Response(data, media_type=mime, headers={"Cache-Control": "private, no-store", "Content-Disposition": "inline"})


@r.get("/cards/{cid}")
def show_card(cid: str, request: Request, db: Session = Depends(get_db, scope="function")):
    u = _user(request, db)
    c = db.get(SchemeCard, cid)
    if not c or c.household_id != u.household_id:
        raise HTTPException(404)
    return _card(c, full=True)


@r.delete("/cards/{cid}")
def del_card(cid: str, request: Request, db: Session = Depends(get_db, scope="function")):
    u = _user(request, db)
    c = db.get(SchemeCard, cid)
    if not c or c.household_id != u.household_id:
        raise HTTPException(404)
    db.delete(c)
    return {"ok": True}


@r.get("/doctors")
def doctors_near(specialty: str = "", lat: float | None = None, lng: float | None = None, db: Session = Depends(get_db, scope="function")):
    """Verified doctors at live partner hospitals, nearest first. Only registrations an admin checked are listed."""
    from .booking import km
    from .models import PartnerUser, Store
    sp = [x.strip().lower() for x in specialty.split(",") if x.strip()]
    out = []
    for d in db.scalars(select(PartnerUser).where(PartnerUser.role == "doctor", PartnerUser.verified == True, PartnerUser.active == True)).all():  # noqa: E712
        s = db.get(Store, d.store_id)
        if not s or not s.active or not s.verified or s.kind != "hospital" or s.notes == "practice":
            continue
        if sp and not any(x in (d.specialty or "").lower() for x in sp):
            continue
        dist = round(km((lat, lng), (s.lat, s.lng)), 1) if lat and lng and s.lat is not None else None
        prof = s.profile or {}
        out.append({"name": d.name or "Doctor", "specialty": d.specialty, "hospital": s.name, "area": s.area, "phone": s.phone, "km": dist,
                    "schemes": prof.get("schemes") or (prof.get("cover") or {}).get("schemes") or [], "rating": s.rating or None})
    out.sort(key=lambda x: (x["km"] is None, x["km"] or 0))
    return {"rows": out[:6]}


class QuoteIn(BaseModel):
    cover: int = 500000
    note: str = ""


@r.post("/quote-interest")
def quote_interest(b: QuoteIn, request: Request, db: Session = Depends(get_db, scope="function")):
    """Until a licensed broker is signed, "Notify me" records the interest — nothing is shared with anyone."""
    from .models import Setting
    u = _user(request, db)
    row = db.get(Setting, "insurance_interest")
    v = dict(row.value or {}) if row else {}
    v[u.household_id] = {"cover": max(100000, min(10000000, b.cover)), "t": int(__import__("time").time())}
    if row:
        row.value = v
    else:
        db.add(Setting(key="insurance_interest", value=v))
    return {"ok": True}


@r.get("/cards/{cid}/hospitals")
def network(cid: str, request: Request, lat: float | None = None, lng: float | None = None, km: float = 10,
            db: Session = Depends(get_db, scope="function")):
    """Live, verified hospitals near the family that say they take this card cashless, nearest first. A hospital's
    list is what it told us; the insurer's own network list is the final word, so its link is shown beside it."""
    from .booking import km as dist
    from .campus import accepts
    from .models import Household, Store
    u = _user(request, db)
    c = db.get(SchemeCard, cid)
    if not c or c.household_id != u.household_id:
        raise HTTPException(404)
    if lat is None or lng is None:
        h = db.get(Household, u.household_id)
        lat, lng = (h.lat, h.lng) if h else (None, None)
    radius = max(1.0, min(50.0, float(km or 10)))
    st = cover_status(c.valid_until, (c.terms or {}).get("valid_from") or "")
    tpa = (c.terms or {}).get("tpa") or ""
    rows = []
    for s in db.scalars(select(Store).where(Store.kind == "hospital", Store.active == True, Store.verified == True)).all():  # noqa: E712
        if not accepts(s, c.scheme, c.insurer or SCHEMES.get(c.scheme, {}).get("name", ""), tpa):
            continue
        d = round(dist((lat, lng), (s.lat, s.lng)), 1) if lat is not None and lng is not None and s.lat is not None else None
        if d is not None and d > radius:
            continue
        rows.append({"id": s.id, "name": s.name, "area": s.area or s.city, "km": d, "phone": s.phone, "open24": bool(s.open_24h),
                     "rating": s.rating if s.rating_n else None, "ratingN": s.rating_n or 0, "lat": s.lat, "lng": s.lng})
    rows.sort(key=lambda x: (x["km"] is None, x["km"] or 0, -(x["rating"] or 0)))
    warn = "" if st["status"] in ("active", "expiring") else st["statusText"]
    return {"card": {"id": c.id, "name": c.insurer or SCHEMES.get(c.scheme, {}).get("name", c.scheme), "last4": c.last4, **st},
            "km": radius, "rows": rows[:20], "warning": warn,
            "networkUrl": (c.terms or {}).get("network_url") or SCHEMES.get(c.scheme, {}).get("url", ""),
            "note": "Call the hospital's insurance desk with your card before admission. The insurer's network list is final."}
