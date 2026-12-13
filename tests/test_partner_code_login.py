"""Partners sign in with a one-time code to their mobile or email; codes are stored against a keyed hash (13 Dec 2026).

Run: python -m pytest -q tests/test_partner_code_login.py
"""
import os
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_partner_code_login.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

import server  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.models import PartnerUser, Store  # noqa: E402
from api.security import hash_pw  # noqa: E402

Base.metadata.create_all(engine)
H = {"x-tht": "1"}


def _client():
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    return c


def _staff(**kw):
    tag = uuid.uuid4().hex[:6]
    mob = "97" + str(uuid.uuid4().int)[-8:]
    with session() as db:
        s = Store(kind="pharmacy", name="Pharmacy", city="Chennai", lat=13.0, lng=80.2, active=True, verified=True)
        db.add(s)
        db.flush()
        u = PartnerUser(store_id=s.id, email=f"ph{tag}@shop.test", phone=mob, name="Pharmacist", role="pharmacist",
                        pw_hash=hash_pw("Zq!8vB#2mLp@9xT"), active=True, must_change=False, **kw)
        db.add(u)
        db.flush()
        return u.id, u.email, mob


def test_partner_signs_in_with_a_code_sent_to_their_mobile_or_email():
    uid, email, mob = _staff()
    for ident in (mob, email.upper()):
        c = _client()
        r = c.post("/api/partner/login/code", json={"id": ident}).json()
        assert r["flow"] and r["demo"]
        assert c.post("/api/partner/login/code/verify", json={"flow": r["flow"], "code": "000000" if r["demo"] != "000000" else "111111"}).status_code == 400
        me = c.post("/api/partner/login/code/verify", json={"flow": r["flow"], "code": r["demo"]})
        assert me.status_code == 200 and me.json()["user"]["id"] == uid
        assert c.get("/api/partner/me").status_code == 200
    with engine.connect() as cx:                       # no email or mobile readable in the codes table
        rows = [r[0] for r in cx.execute(text("select target from otp_codes")).all()]
    assert rows and all(t.startswith("h:") for t in rows) and not any(mob in t or "@" in t for t in rows)


def test_unknown_or_turned_off_sign_ins_get_the_same_answer_and_cannot_sign_in():
    c = _client()
    r = c.post("/api/partner/login/code", json={"id": "nobody-" + uuid.uuid4().hex[:6] + "@shop.test"}).json()
    assert r["sentTo"] == "the email on this sign-in" and "demo" not in r
    assert c.post("/api/partner/login/code/verify", json={"flow": r["flow"], "code": "123456"}).status_code == 400
    uid, email, _ = _staff()
    with session() as db:
        db.get(PartnerUser, uid).active = False
    r = c.post("/api/partner/login/code", json={"id": email}).json()
    assert "demo" not in r
    assert c.post("/api/partner/login/code/verify", json={"flow": r["flow"], "code": "123456"}).status_code == 400
