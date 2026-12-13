"""No SMS route yet (7 Dec 2026): every one-time code goes by email. An email creates the account, the mobile number is
saved alongside it, and a mobile number signs in with a code sent to its account's email."""
import os
import random

os.environ.setdefault("PWNED_CHECK", "0")
os.environ.setdefault("OTP_DEMO", "1")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_email_codes.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.auth import otp_target  # noqa: E402
import server  # noqa: E402

H = {"x-tht": "1"}


@pytest.fixture(autouse=True)
def _no_phone_codes(monkeypatch):
    monkeypatch.setenv("PHONE_CODES", "0")


def phone():
    return "9" + "".join(random.choice("0123456789") for _ in range(9))


def email():
    return "fam" + "".join(random.choice("0123456789") for _ in range(8)) + "@example.com"


def cool():
    from api.db import session
    from api.models import OtpCode
    with session() as db:
        db.query(OtpCode).update({"created": OtpCode.created - 120})


def client():
    c = TestClient(server.app)
    c.__enter__()
    return c


def make(c, em, ph):
    s = c.post("/api/v1/auth/otp/start", json={"id": em}, headers=H).json()
    assert s.get("demo") and s["channel"] == "email", s
    v = c.post("/api/v1/auth/otp/verify", json={"flow": s["flow"], "code": s["demo"]}, headers=H).json()
    assert v.get("newAccount") and v["channel"] == "email" and v.get("email"), v
    return v["newAccount"]


def test_config_says_no_mobile_codes():
    c = client()
    cfg = c.get("/api/v1/auth/config", headers=H).json()
    assert cfg["phoneCodes"] is False and cfg["sms"] is False and cfg["rsms"] is False and not cfg["firebase"]


def test_email_creates_account_with_mobile_saved():
    c, em, ph = client(), email(), phone()
    flow = make(c, em, ph)
    no_mob = c.post("/api/v1/auth/otp/create", json={"flow": flow, "name": "Priya Raman", "terms": True}, headers=H)
    assert no_mob.status_code == 400 and "mobile" in no_mob.text
    ok = c.post("/api/v1/auth/otp/create", json={"flow": flow, "name": "Priya Raman", "terms": True, "backup": ph}, headers=H)
    assert ok.status_code == 200, ok.text
    assert "verifyNext" not in ok.json()                 # no SMS to send
    me = c.get("/api/v2/me", headers=H).json()["user"]
    assert me["email"] == em and me["phone"].endswith(ph)


def test_mobile_number_gets_its_code_by_email():
    c, em, ph = client(), email(), phone()
    c.post("/api/v1/auth/otp/create", json={"flow": make(c, em, ph), "name": "Kavya Iyer", "terms": True, "backup": ph}, headers=H)
    c.post("/api/v1/auth/logout", headers=H)
    cool()
    s = c.post("/api/v1/auth/otp/start", json={"id": ph}, headers=H).json()
    assert s["channel"] == "email" and s["viaEmail"] and s["sentTo"] == "the email on this account"
    from api.db import session
    from api.models import OtpCode
    with session() as db:
        assert db.query(OtpCode).filter(OtpCode.target == otp_target(em)).count() >= 2     # sign-up code, then this one
        assert db.query(OtpCode).filter(OtpCode.target == otp_target(ph)).count() == 0   # nothing went to the number
    v = c.post("/api/v1/auth/otp/verify", json={"flow": s["flow"], "code": s["demo"]}, headers=H)
    assert v.status_code == 200, v.text
    assert c.get("/api/v2/me", headers=H).json()["user"]["email"] == em


def test_unknown_mobile_looks_the_same_and_creates_nothing():
    c = client()
    s = c.post("/api/v1/auth/otp/start", json={"id": phone()}, headers=H)
    assert s.status_code == 200
    j = s.json()
    assert j["channel"] == "email" and j["viaEmail"] and "demo" not in j and "newAccount" not in j
    bad = c.post("/api/v1/auth/otp/verify", json={"flow": j["flow"], "code": "123456"}, headers=H)
    assert bad.status_code == 400


def test_verifying_a_mobile_says_why_it_cannot():
    c, em, ph = client(), email(), phone()
    c.post("/api/v1/auth/otp/create", json={"flow": make(c, em, ph), "name": "Arun Kumar", "terms": True, "backup": ph}, headers=H)
    r = c.post("/api/v1/auth/contact/start", json={"value": phone()}, headers=H)
    assert r.status_code == 400 and "can't get codes" in r.json()["detail"]


def test_sign_in_screen_follows_the_server():
    uh = open("web/uh.html", encoding="utf-8").read()
    assert "mob=cfg.phoneCodes!==false&&!!cfg.sms" in uh
    assert "Verify your email</h1>" in uh and "Create your account with your email." in uh
    assert "out.channel==='email'" in uh and "Your mobile number<input" in uh
