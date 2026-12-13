"""Business flows checked end to end (13 Dec 2026): insurance cards and cashless hospitals near the family, a hospital
with its own pharmacy and lab (one plan, one sign-in, one patient bill), and the team scorecard.

Run: python -m pytest -q tests/test_business_flows.py
"""
import datetime as dt
import os
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_business_flows.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

import server  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.models import Appointment, CounterBill, LabVisit, PartnerUser, Store, Token, now  # noqa: E402
from api.security import hash_pw  # noqa: E402

Base.metadata.create_all(engine)
H = {"x-tht": "1"}
PW = "Zq!8vB#2mLp@9xT"
HOME = (13.0827, 80.2707)


def _family():
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    u = uuid.uuid4().hex[:6]
    r = c.post("/api/v1/auth/signup/start", json={"name": "Meena Iyer", "email": f"m{u}@ex.com", "phone": "9" + str(uuid.uuid4().int)[-9:].zfill(9),
                                                   "password": "Mango-river-kite-82!", "terms": True}).json()
    assert c.post("/api/v1/auth/signup/verify", json={"flow": r["flow"], "code": r["demo"]}).status_code == 200
    pid = c.post("/api/v2/people", json={"name": "Meena Iyer", "profile": {"dob": "1980-02-11", "sex": "female"}}).json()["id"]
    return c, pid


def _hospital(lat=13.085, lng=80.272, verified=True, cover=None):
    tag = uuid.uuid4().hex[:6]
    with session() as db:
        s = Store(kind="hospital", name=f"Sri Care {tag}", city="Chennai", lat=lat, lng=lng, active=True, verified=verified,
                  owner_email=f"own{tag}@hosp.test", phone="04400000000", profile={"cover": cover} if cover else None)
        db.add(s)
        db.flush()
        owner = PartnerUser(store_id=s.id, email=f"own{tag}@hosp.test", name="Owner", role="owner", pw_hash=hash_pw(PW), active=True, must_change=False)
        doc = PartnerUser(store_id=s.id, email=f"doc{tag}@hosp.test", name="Anand", role="doctor", pw_hash=hash_pw(PW), active=True,
                          must_change=False, fee=400, verified=True, specialty="General medicine")
        desk = PartnerUser(store_id=s.id, email=f"desk{tag}@hosp.test", name="Desk", role="staff", pw_hash=hash_pw(PW), active=True, must_change=False)
        db.add_all([owner, doc, desk])
        db.flush()
        return s.id, owner.email, doc.id, desk.email


def _login(email):
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    r = c.post("/api/partner/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return c


def _iso(days):
    return (dt.date.today() + dt.timedelta(days=days)).isoformat()


# ---- insurance ---------------------------------------------------------------------------------------------------------
def test_insurance_card_status_and_validation():
    c, pid = _family()
    base = {"scheme": "private", "number": "SH/2026/778812", "insurer": "Star Health", "plan": "Family Optima", "sumInsured": 500000, "members": [pid]}
    ok = c.post("/api/v2/schemes/cards", json={**base, "validUntil": _iso(200)}).json()
    assert ok["status"] == "active" and ok["members"] == [pid]
    soon = c.post("/api/v2/schemes/cards", json={**base, "number": "SH/2026/778813", "validUntil": _iso(10)}).json()
    assert soon["status"] == "expiring" and soon["daysLeft"] == 10
    old = c.post("/api/v2/schemes/cards", json={**base, "number": "SH/2025/111111", "validUntil": _iso(-3)}).json()
    assert old["status"] == "expired"
    later = c.post("/api/v2/schemes/cards", json={**base, "number": "SH/2027/222222", "validFrom": _iso(5), "validUntil": _iso(370)}).json()
    assert later["status"] == "not_started"
    assert c.post("/api/v2/schemes/cards", json={**base, "number": "X1234567", "validFrom": _iso(10), "validUntil": _iso(5)}).status_code == 400
    assert c.post("/api/v2/schemes/cards", json={**base, "number": "X1234568", "validUntil": "2027-02-30"}).status_code == 400
    assert c.post("/api/v2/schemes/cards", json={**base, "number": "X1234569", "validUntil": "2290-01-01"}).status_code == 400
    assert c.post("/api/v2/schemes/cards", json={"scheme": "pmjay", "number": "PMJ12345", "sumInsured": 90_000_000}).status_code == 400
    assert c.post("/api/v2/schemes/cards", json={**base, "number": "123412341234"}).status_code == 400   # Aadhaar is refused


def test_a_card_cannot_name_another_familys_person():
    c1, pid1 = _family()
    c2, _ = _family()
    card = c2.post("/api/v2/schemes/cards", json={"scheme": "private", "number": "NB-99887766", "insurer": "Niva Bupa", "members": [pid1],
                                                  "validUntil": _iso(100)}).json()
    assert card["members"] == []


def test_insurer_name_and_claims_are_encrypted_at_rest():
    c, pid = _family()
    card = c.post("/api/v2/schemes/cards", json={"scheme": "private", "number": "HD-55443322", "insurer": "HDFC ERGO", "plan": "Optima Secure",
                                                 "validUntil": _iso(90)}).json()
    with engine.connect() as cx:
        raw = cx.execute(text("select insurer, plan from scheme_cards where id=:i"), {"i": card["id"]}).one()
    assert raw[0].startswith("e1:") and raw[1].startswith("e1:") and "HDFC" not in raw[0]
    assert c.get("/api/v2/schemes/cards").json()["rows"][0]["name"] == "HDFC ERGO"


def test_cashless_hospitals_near_the_family_for_their_card():
    c, pid = _family()
    yes, *_ = _hospital(cover={"insurers": ["Star Health", "Medi Assist (TPA)"], "schemes": ["cmchis"], "cashless": True})
    no, *_ = _hospital(cover={"insurers": ["Niva Bupa"], "schemes": [], "cashless": True})
    far, *_ = _hospital(lat=13.60, lng=80.27, cover={"insurers": ["Star Health"], "cashless": True})
    hidden, *_ = _hospital(verified=False, cover={"insurers": ["Star Health"], "cashless": True})
    card = c.post("/api/v2/schemes/cards", json={"scheme": "private", "number": "SHA-12121212", "insurer": "Star Health Insurance",
                                                 "validUntil": _iso(300)}).json()
    out = c.get(f"/api/v2/schemes/cards/{card['id']}/hospitals", params={"lat": HOME[0], "lng": HOME[1], "km": 10}).json()
    ids = [x["id"] for x in out["rows"]]
    assert yes in ids and no not in ids and far not in ids and hidden not in ids
    assert out["warning"] == "" and out["card"]["status"] == "active"
    gov = c.post("/api/v2/schemes/cards", json={"scheme": "cmchis", "number": "TN-CM-778899", "validUntil": _iso(-1)}).json()
    out = c.get(f"/api/v2/schemes/cards/{gov['id']}/hospitals", params={"lat": HOME[0], "lng": HOME[1]}).json()
    assert yes in [x["id"] for x in out["rows"]] and "Expired" in out["warning"]
    other, _ = _family()
    assert other.get(f"/api/v2/schemes/cards/{card['id']}/hospitals").status_code == 404


def test_hospital_sets_the_cover_it_accepts():
    sid, owner, _doc, desk = _hospital()
    o = _login(owner)
    r = o.put("/api/partner/cover", json={"insurers": ["Star Health", " star health ", "ICICI Lombard"], "schemes": ["pmjay", "bogus"]}).json()
    assert r["insurers"] == ["ICICI Lombard", "Star Health"] and r["schemes"] == ["pmjay"]
    assert _login(desk).put("/api/partner/cover", json={"insurers": []}).status_code == 403


# ---- a hospital with its own pharmacy and lab ---------------------------------------------------------------------------
def test_hospital_adds_its_own_pharmacy_and_lab_and_the_owner_moves_between_them():
    from api import saas
    sid, owner, _doc, desk = _hospital()
    o = _login(owner)
    first = o.get("/api/partner/campus").json()
    assert first["campus"] and {x["kind"] for x in first["canAdd"]} == {"pharmacy", "lab"}
    ph = o.post("/api/partner/campus/units", json={"kind": "pharmacy", "licence": "TN-CHN-20B-1234"}).json()["unit"]
    lab = o.post("/api/partner/campus/units", json={"kind": "lab"}).json()["unit"]
    assert not ph["live"] and not lab["live"]                     # hidden from families until verified
    assert any("lab registration" in m for m in lab["missing"])
    assert o.post("/api/partner/campus/units", json={"kind": "lab"}).status_code == 409
    assert _login(desk).post("/api/partner/campus/units", json={"kind": "pharmacy"}).status_code == 403
    assert len(o.get("/api/partner/campus").json()["units"]) == 3
    assert o.post("/api/partner/campus/switch", json={"storeId": ph["id"]}).json()["store"]["kind"] == "pharmacy"
    assert o.get("/api/partner/campus").json()["units"][1]["current"] is True
    assert o.post("/api/partner/campus/units", json={"kind": "lab"}).status_code == 400   # units are added from the hospital
    assert o.post("/api/partner/campus/switch", json={"storeId": sid}).status_code == 200
    other, *_ = _hospital()
    assert o.post("/api/partner/campus/switch", json={"storeId": other}).status_code == 404
    with session() as db:                                         # one plan for the campus
        assert saas.row_for(db, db.get(Store, ph["id"])).store_id == sid


def test_one_bill_for_a_patient_across_the_hospital_pharmacy_and_lab():
    sid, owner, doc, desk = _hospital()
    o = _login(owner)
    ph = o.post("/api/partner/campus/units", json={"kind": "pharmacy"}).json()["unit"]["id"]
    lab = o.post("/api/partner/campus/units", json={"kind": "lab"}).json()["unit"]["id"]
    phone = "98" + str(uuid.uuid4().int)[-8:]
    day = dt.datetime.now().strftime("%Y-%m-%d")
    with session() as db:
        db.add(Token(store_id=sid, doctor_id=doc, household_id="", phone=phone, member="Ravi", day=day, number=1, state="done", paid=""))
        db.add(LabVisit(store_id=lab, no=1, phone=phone, patient={"name": "Ravi"}, tests=[{"code": "cbc", "name": "CBC", "price": 350}], total=350, pay="upi"))
        db.add(CounterBill(store_id=ph, no=7, lines=[{"sku": "para500", "name": "Paracetamol", "qty": 1}], total=42, pay="cash", phone=phone))
        db.add(CounterBill(store_id=ph, no=8, lines=[], total=999, pay="cash", phone="9000000000"))   # someone else
    b = _login(desk).get("/api/partner/campus/bill", params={"phone": phone}).json()
    assert [s["kind"] for s in b["sections"]] == ["hospital", "pharmacy", "lab"] or sorted(s["kind"] for s in b["sections"]) == ["hospital", "lab", "pharmacy"]
    assert b["total"] == 400 + 350 + 42 and b["due"] == 400 and b["paid"] == 392
    assert phone not in str(b)                                    # the full number is not echoed back
    assert _login(desk).get("/api/partner/campus/bill", params={"phone": "123"}).status_code == 400


def test_team_scorecard_counts_what_each_person_did():
    sid, owner, doc, desk = _hospital()
    t = now()
    with session() as db:
        for i, st in enumerate(("done", "done", "skipped")):
            db.add(Token(store_id=sid, doctor_id=doc, household_id="", phone="", day="", number=i + 1, state=st, paid="upi",
                         created=t - 3600, started_at=t - 3000, done_at=t - 2400 if st == "done" else None))
        db.add(Appointment(store_id=sid, doctor_id=doc, household_id="h", status="done", rating=5, rating_note="Explained everything"))
        db.add(Appointment(store_id=sid, doctor_id=doc, household_id="h", status="missed"))
    sc = _login(owner).get("/api/partner/team/scorecard", params={"days": 7}).json()
    d = next(p for p in sc["people"] if p["id"] == doc)
    m = d["metrics"]
    assert m["seen"] == 2 and m["skipped"] == 1 and m["booked"] == 2 and m["noShow"] == 1 and m["reviews"] == 1
    assert m["fees"] == 800 and m["waitMin"] == 10.0 and m["consultMin"] == 10.0
    assert _login(desk).get("/api/partner/team/scorecard").status_code == 403
