"""Sign-in contacts are encrypted at rest and found through keyed lookup hashes (13 Dec 2026).

Run: python -m pytest -q tests/test_login_encryption.py
"""
import os
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_login_encryption.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

import server  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.fieldcrypt import backfill_accounts, email_key, phone_key  # noqa: E402
from api.models import PartnerUser, Store, User  # noqa: E402
from api.security import hash_pw  # noqa: E402

Base.metadata.create_all(engine)
H = {"x-tht": "1"}
PW = "Zq!8vB#2mLp@9xT"


def _signup(email, phone):
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    r = c.post("/api/v1/auth/signup/start", json={"name": "Lakshmi", "email": email, "phone": phone, "password": "Mango-river-kite-82!", "terms": True})
    return c, r


def test_family_contacts_are_stored_encrypted_and_sign_in_still_finds_them():
    u = uuid.uuid4().hex[:6]
    email, phone = f"Lak{u}@Example.com", "9" + str(uuid.uuid4().int)[-9:].zfill(9)
    c, r = _signup(email, phone)
    assert c.post("/api/v1/auth/signup/verify", json={"flow": r.json()["flow"], "code": r.json()["demo"]}).status_code == 200
    with engine.connect() as cx:
        raw = cx.execute(text("select email, phone, email_ix, phone_ix from users where email_ix = :k"), {"k": email_key(email)}).one()
    assert raw[0].startswith("e1:") and raw[1].startswith("e1:") and "example" not in raw[0].lower() and phone not in raw[1]
    assert raw[2] == email_key(email.lower()) and raw[3] == phone_key("+91" + phone)
    # the same email in other capitals, or the same mobile written differently, is the same account
    _, again = _signup(email.upper(), "9" + str(uuid.uuid4().int)[-9:].zfill(9))
    _, again2 = _signup(f"other{u}@example.com", "+91 " + phone)
    assert again.status_code == 409 or "already" in again.text.lower()
    assert again2.status_code == 409 or "already" in again2.text.lower()
    with session() as db:
        me = db.scalar(select(User).where(User.email_ix == email_key(email)))
        assert me.email.lower() == email.lower() and me.phone.endswith(phone)


def test_partner_signs_in_by_email_or_mobile_with_encrypted_contacts():
    tag = uuid.uuid4().hex[:6]
    mob = "98" + str(uuid.uuid4().int)[-8:]
    with session() as db:
        s = Store(kind="lab", name="Lab", city="Chennai", lat=13.0, lng=80.2, active=True, verified=True)
        db.add(s)
        db.flush()
        db.add(PartnerUser(store_id=s.id, email=f"tech{tag}@lab.test", phone=mob, name="Tech", role="tech", pw_hash=hash_pw(PW), active=True, must_change=False))
    with engine.connect() as cx:
        raw = cx.execute(text("select email, phone from partner_users where email_ix = :k"), {"k": email_key(f"tech{tag}@lab.test")}).one()
    assert raw[0].startswith("e1:") and raw[1].startswith("e1:")
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    assert c.post("/api/partner/login", json={"email": f"TECH{tag}@lab.test", "password": PW}).status_code == 200
    c2 = TestClient(server.app)
    c2.__enter__()
    c2.headers.update(H)
    assert c2.post("/api/partner/login", json={"email": "+91 " + mob, "password": PW}).status_code == 200


def test_accounts_from_before_encryption_get_their_hashes_at_startup():
    """Production rows written before this change have plain contacts and no hashes: startup fills them, so sign-in works."""
    uid, em, ph = "u" + uuid.uuid4().hex[:12], f"old{uuid.uuid4().hex[:6]}@example.com", "+91" + "9" + str(uuid.uuid4().int)[-9:].zfill(9)
    with session() as db:
        db.add(User(id=uid, name="Old account", email="placeholder@example.com"))
    with engine.begin() as cx:                      # as an old row looked: plain contacts, no hashes
        cx.execute(text("update users set email = :e, phone = :p, email_ix = NULL, phone_ix = NULL where id = :i"), {"e": em, "p": ph, "i": uid})
    with engine.begin() as cx:
        backfill_accounts(cx)
    with session() as db:
        u = db.scalar(select(User).where(User.email_ix == email_key(em)))
        assert u is not None and u.id == uid and u.phone == ph
        assert db.scalar(select(User.id).where(User.phone_ix == phone_key(ph[-10:]))) == uid


def test_comparing_an_encrypted_column_in_sql_fails_loudly():
    with pytest.raises(TypeError):
        select(User).where(User.email == "a@b.c")
    with pytest.raises(TypeError):
        select(PartnerUser).where(PartnerUser.phone.like("%123"))
