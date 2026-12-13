"""Admin-team sign-in contacts and partners' business emails are encrypted at rest (13 Dec 2026).

Run: python -m pytest -q tests/test_admin_store_encryption.py
"""
import os
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_admin_store_encryption.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

import server  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.fieldcrypt import email_key  # noqa: E402
from api.models import Admin, Store  # noqa: E402
from api.security import hash_pw  # noqa: E402

Base.metadata.create_all(engine)


def test_admin_email_and_phone_are_encrypted_and_sign_in_finds_the_admin():
    em, pw = f"ops{uuid.uuid4().hex[:6]}@urbanhealth.test", "Zq!8vB#2mLp@9xT"
    with session() as db:
        db.add(Admin(email=em, phone="+919800012345", pw_hash=hash_pw(pw), role="owner"))
    with engine.connect() as cx:
        raw = cx.execute(text("select email, phone from admins where email_ix = :k"), {"k": email_key(em)}).one()
    assert raw[0].startswith("e1:") and raw[1].startswith("e1:") and "urbanhealth" not in raw[0]
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update({"x-tht": "1"})
    r = c.post("/api/admin/login", json={"email": em.upper(), "password": pw})
    assert r.status_code in (200, 428), r.text            # 428: found, now asks for the authenticator app


def test_store_business_email_is_encrypted_and_branches_still_group_by_owner():
    own = f"owner{uuid.uuid4().hex[:6]}@clinic.test"
    with session() as db:
        a = Store(kind="pharmacy", name="A", city="Chennai", lat=13.0, lng=80.2, owner_email=own)
        b = Store(kind="pharmacy", name="B", city="Chennai", lat=13.0, lng=80.2, owner_email=own.upper())
        db.add_all([a, b])
        db.flush()
        ids = {a.id, b.id}
    with engine.connect() as cx:
        raws = [r[0] for r in cx.execute(text("select owner_email from stores where owner_ix = :k"), {"k": email_key(own)}).all()]
    assert len(raws) == 2 and all(x.startswith("e1:") for x in raws)
    with session() as db:
        got = {s.id for s in db.scalars(select(Store).where(Store.owner_ix == email_key(own))).all()}
        assert got == ids and db.get(Store, a.id).owner_email == own
