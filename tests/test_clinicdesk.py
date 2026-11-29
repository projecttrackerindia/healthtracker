"""The clinic desk: follow-ups from the signed prescription, reminders, 'booked' worked out, vitals, claims.

Run: python -m pytest -q tests/test_clinicdesk.py
"""
import os
import uuid
from datetime import date, timedelta

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_clinicdesk.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.models import Household, PartnerUser, Store  # noqa: E402
from api.security import hash_pw  # noqa: E402

H = {"x-tht": "1"}
PW = "Zq!8vB#2mLp@9xT"
Base.metadata.create_all(engine)


def clinic():
    tag = uuid.uuid4().hex[:8]
    with session() as db:
        s = Store(kind="hospital", name=f"Lotus {tag}", city="Chennai", lat=13.0, lng=80.2, active=True, verified=True, phone="04424400000")
        db.add(s)
        db.flush()
        db.add(PartnerUser(store_id=s.id, email=f"desk{tag}@c.test", name="Desk", role="owner", pw_hash=hash_pw(PW), active=True, must_change=False))
        d = PartnerUser(store_id=s.id, email=f"doc{tag}@c.test", name="S. Anand", role="doctor", reg_no="TN-1", verified=True,
                        pw_hash=hash_pw(PW), active=True, must_change=False)
        h = Household(key=uuid.uuid4().hex, name="Ravi's family", city="Chennai")
        db.add_all([d, h])
        db.flush()
        return s.id, tag, d.id


def client(email):
    c = TestClient(server.app)
    assert c.post("/api/partner/login", json={"email": email, "password": PW}, headers=H).status_code == 200
    return c


def test_follow_up_from_prescription_and_booked():
    sid, tag, did = clinic()
    desk, doc = client(f"desk{tag}@c.test"), client(f"doc{tag}@c.test")
    t = desk.post("/api/partner/queue/add", headers=H, json={"store": sid, "doctor": did, "member": "Ravi Kumar", "phone": "9444018123", "why": "Sugar review"}).json()
    assert desk.post(f"/api/partner/clinic/tokens/{t['id']}/vitals", headers=H, json={"bp": "138/86", "weight": 78}).status_code == 200
    assert desk.post(f"/api/partner/clinic/tokens/{t['id']}/vitals", headers=H, json={"bp": "999"}).status_code == 400
    desk.post(f"/api/partner/clinic/tokens/{t['id']}/paid", headers=H, json={"how": "upi"})
    q = desk.get(f"/api/partner/queue?doctor={did}", headers=H).json()
    assert q["tokens"][0]["vitals"]["bp"] == "138/86" and q["tokens"][0]["paid"] == "upi"
    doc.post(f"/api/partner/queue/{t['id']}/move", headers=H, json={"to": "called"})
    nxt = (date.today() + timedelta(days=3)).isoformat()
    r = doc.put(f"/api/partner/queue/{t['id']}/rx", headers=H, json={"items": [{"name": "Atorva 10", "frequency": "od", "duration": "90 days"}],
                                                                   "diagnosis": "Type 2 diabetes review", "nextVisit": nxt, "tests": [{"name": "HbA1c", "when": "3 months"}]})
    assert r.status_code == 200, r.text
    td = desk.get("/api/partner/clinic/today", headers=H).json()
    f = td["open"][0]
    assert td["kpi"]["due"] == 1 and f["name"] == "Ravi Kumar" and "HbA1c" in f["reason"] and not f["booked"]
    rm = desk.post(f"/api/partner/clinic/follows/{f['id']}/remind", headers=H).json()
    assert rm["how"] == "desk" and rm["link"].startswith("https://wa.me/919444018123")
    desk.post(f"/api/partner/clinic/follows/{f['id']}/queue", headers=H)
    td = desk.get("/api/partner/clinic/today", headers=H).json()
    assert td["kpi"]["booked"] == 1 and td["open"] == []


def test_manual_follow_and_claims():
    sid, tag, did = clinic()
    desk = client(f"desk{tag}@c.test")
    r = desk.post("/api/partner/clinic/follows", headers=H, json={"name": "Kamala V.", "doctorId": did, "reason": "Knee, MRI review",
                                                                 "due": (date.today() - timedelta(days=2)).isoformat()})
    assert r.status_code == 200
    td = desk.get("/api/partner/clinic/today", headers=H).json()
    assert td["kpi"]["missed"] == 1
    assert desk.post(f"/api/partner/clinic/follows/{r.json()['follow']['id']}/remind", headers=H).status_code == 400
    c = desk.post("/api/partner/clinic/claims", headers=H, json={"name": "Kamala V.", "phone": "9840011223", "insurer": "Insurer", "what": "Knee MRI and consult",
                                                                "docs": ["Policy card and ID", "Doctor’s note and estimate", "X-ray report"]}).json()["claim"]
    c = desk.post(f"/api/partner/clinic/claims/{c['id']}/doc", headers=H, json={"label": "Policy card and ID", "have": True}).json()["claim"]
    assert c["have"] == 1 and c["need"] == 3
    a = desk.post(f"/api/partner/clinic/claims/{c['id']}/ask", headers=H, json={"label": "X-ray report"}).json()
    assert a["how"] == "desk" and "x-ray" in a["link"].lower()


def test_clinic_only():
    tag = uuid.uuid4().hex[:8]
    with session() as db:
        s = Store(kind="lab", name=f"L {tag}", city="Chennai", lat=13.0, lng=80.2, active=True, verified=True)
        db.add(s)
        db.flush()
        db.add(PartnerUser(store_id=s.id, email=f"l{tag}@c.test", name="L", role="owner", pw_hash=hash_pw(PW), active=True, must_change=False))
    assert client(f"l{tag}@c.test").get("/api/partner/clinic/today", headers=H).status_code == 404


def test_clash_check():
    sid, tag, did = clinic()
    desk = client(f"desk{tag}@c.test")
    t = desk.post("/api/partner/queue/add", headers=H, json={"store": sid, "doctor": did, "member": "Kamala V", "phone": "9444018124", "why": "Knee"}).json()
    doc = client(f"doc{tag}@c.test")
    c = doc.post(f"/api/partner/queue/{t['id']}/rx/check", headers=H, json={"items": [{"name": "Ecosprin 75"}, {"name": "Brufen 400"}, {"name": "Warf 5"}]}).json()
    assert any(w["kind"] == "pair" for w in c["warnings"])
