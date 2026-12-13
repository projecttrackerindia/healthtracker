"""Accounts made with only a mobile number, now that sign-in codes go only by email (7 Dec 2026): support can add an email
after checking it is the person, and the next code then reaches it and verifies it."""
import os
import time
import uuid

os.environ["DATABASE_URL"] = "sqlite:///./data/test_mobile_only.db"
os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")

from fastapi.testclient import TestClient  # noqa: E402

from api.fieldcrypt import email_key, phone_key  # noqa: E402
import server  # noqa: E402
from api import totp  # noqa: E402

H = {"x-tht": "1"}
UH = open(os.path.join(os.path.dirname(__file__), "..", "web", "uh.html"), encoding="utf-8").read()


def admin(email, pw="Chennai#Rain2026!x"):
    from api.db import SessionLocal
    from api.models import Admin
    from api.security import hash_pw
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    with SessionLocal() as db:
        if not db.query(Admin).filter(Admin.email_ix == __import__("api.fieldcrypt", fromlist=["email_key"]).email_key(email)).first():
            db.add(Admin(email=email, pw_hash=hash_pw(pw), role="owner"))
            db.commit()
    r = c.post("/api/admin/login", json={"email": email, "password": pw})
    if r.status_code == 428:   # where an authenticator is required, set it up as a new admin would
        d = r.json()["detail"]
        r = c.post("/api/admin/login", json={"email": email, "password": pw, "totp": totp._code(d["secret"], int(time.time() // 30)), "enrol": d["enrol"]})
    assert r.status_code == 200, r.text
    return c


def mobile_only():
    """An account as the app made them before 7 Dec: a verified mobile and no email."""
    from api.db import SessionLocal
    from api.models import User
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    u = uuid.uuid4().hex[:8]
    phone = "9" + str(uuid.uuid4().int)[-9:].zfill(9)
    r = c.post("/api/v1/auth/signup/start", json={"name": "Ravi K", "email": f"{u}@example.com", "phone": phone, "password": "Zq!8vB#2mLp@9xT", "terms": True})
    assert c.post("/api/v1/auth/signup/verify", json={"flow": r.json()["flow"], "code": r.json()["demo"]}).status_code == 200
    with SessionLocal() as db:
        row = db.query(User).filter(User.email_ix == email_key(f"{u}@example.com")).first()
        row.email, row.email_verified, row.phone_verified = "", False, True
        db.commit()
        return row.id, phone


def test_support_adds_an_email_and_the_next_code_verifies_it(monkeypatch):
    uid, phone = mobile_only()
    a = admin(f"ops-{uuid.uuid4().hex[:6]}@urbanhealth.in")
    new = f"ravi-{uuid.uuid4().hex[:6]}@example.com"
    assert a.post(f"/api/admin/users/{uid}", json={"action": "set_email", "email": "not-an-email"}).status_code == 400
    assert a.post(f"/api/admin/users/{uid}", json={"action": "set_email", "email": new.upper()}).status_code == 200
    from api.db import SessionLocal
    from api.models import User
    with SessionLocal() as db:
        row = db.get(User, uid)
        assert row.email == new and row.email_verified is False and row.contact_changed_kind == "email"
    # the same email cannot go on a second account
    other, _ = mobile_only()
    assert a.post(f"/api/admin/users/{other}", json={"action": "set_email", "email": new}).status_code == 409
    # live settings: codes only by email. Asking with the mobile number now reaches the added email, and entering it verifies it
    monkeypatch.setenv("PHONE_CODES", "0")
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    s = c.post("/api/v1/auth/otp/start", json={"id": phone}).json()
    assert s["viaEmail"] and s["demo"]
    assert c.post("/api/v1/auth/otp/verify", json={"flow": s["flow"], "code": s["demo"]}).status_code == 200
    with SessionLocal() as db:
        assert db.get(User, uid).email_verified is True
    # once verified, support cannot change it from the console
    assert a.post(f"/api/admin/users/{uid}", json={"action": "set_email", "email": "x" + new}).status_code == 409


def test_the_app_shows_the_ways_back_in():
    # the code page points mobile-only people to other ways, which include a passkey, the password and support
    assert "No email on it yet? Tap <b>Other ways to sign in</b> below." in UH
    assert "Use a passkey (Face ID or fingerprint)" in UH and "if(q('#o4'))q('#o4').onclick=()=>{sx.close();passkeyLogin()}" in UH
    assert "mailto:support@urbanhealth.in?subject=Add%20an%20email%20to%20my%20Urban%20Health%20account" in UH
    # signed in without an email: asked to add one, at most once a day, and never stacked on another sheet
    assert "async function emailNudge()" in UH and "setTimeout(emailNudge,2600)" in UH and "Date.now()-t<864e5" in UH
