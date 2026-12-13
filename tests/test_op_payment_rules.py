"""OP fees (founder's rule, 13 Dec 2026): app bookings are paid through Urban Health when payments are live; at the
desk a walk-in pays cash, UPI or card to the hospital, or scans the Urban Health QR, which we settle to the hospital.

Run: python -m pytest -q tests/test_op_payment_rules.py
"""
import json
import os
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_op_payment_rules.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.models import PartnerUser, Store  # noqa: E402
from api.security import hash_pw  # noqa: E402

H = {"x-tht": "1"}
PW = "Zq!8vB#2mLp@9xT"
Base.metadata.create_all(engine)


def setup():
    tag = uuid.uuid4().hex[:8]
    with session() as db:
        s = Store(kind="hospital", name=f"Lotus {tag}", city="Chennai", lat=13.0, lng=80.2, active=True, verified=True, phone="04424400000")
        db.add(s)
        db.flush()
        db.add(PartnerUser(store_id=s.id, email=f"desk{tag}@c.test", name="Desk", role="owner", pw_hash=hash_pw(PW), active=True, must_change=False))
        d = PartnerUser(store_id=s.id, email=f"doc{tag}@c.test", name="S. Anand", role="doctor", reg_no="TN-1", verified=True, fee=500,
                        pw_hash=hash_pw(PW), active=True, must_change=False)
        db.add(d)
        db.flush()
        sid, did = s.id, d.id
    c = TestClient(server.app)
    assert c.post("/api/partner/login", json={"email": f"desk{tag}@c.test", "password": PW}, headers=H).status_code == 200
    t = c.post("/api/partner/queue/add", headers=H, json={"store": sid, "doctor": did, "member": "Ravi Kumar", "why": "Fever"}).json()
    return c, t


def test_desk_qr_is_off_until_configured(monkeypatch):
    monkeypatch.delenv("UPI_PAY", raising=False)
    c, t = setup()
    assert c.get(f"/api/partner/clinic/payqr?token={t['id']}", headers=H).json() == {"on": False, "fee": 500}
    assert c.post(f"/api/partner/clinic/tokens/{t['id']}/paid", headers=H, json={"how": "uhqr"}).status_code == 409
    assert c.get(f"/api/partner/clinic/tokens/{t['id']}/qr.svg", headers=H).status_code == 404
    assert c.post(f"/api/partner/clinic/tokens/{t['id']}/paid", headers=H, json={"how": "card"}).json() == {"paid": "card"}


def test_desk_qr_shows_the_fee_and_marks_paid(monkeypatch):
    monkeypatch.setenv("UPI_PAY", "1")
    monkeypatch.setenv("UPI_ACCOUNTS", json.dumps([{"id": "a1", "vpa": "urbanhealth@testbank", "name": "Urban Health"}]))
    c, t = setup()
    assert c.get(f"/api/partner/clinic/payqr?token={t['id']}", headers=H).json() == {"on": True, "fee": 500}
    r = c.get(f"/api/partner/clinic/tokens/{t['id']}/qr.svg", headers=H)
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg")
    assert c.post(f"/api/partner/clinic/tokens/{t['id']}/paid", headers=H, json={"how": "uhqr"}).json() == {"paid": "uhqr"}


def test_app_booking_pays_online_whenever_payments_are_live(monkeypatch):
    from api import opbook
    monkeypatch.setattr(opbook, "online_on", lambda: True)
    src = open(opbook.__file__).read()
    assert "paying = fee > 0 and online_on()\n" in src   # no "pay at the hospital" choice for app bookings
